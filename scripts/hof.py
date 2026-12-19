#!/usr/bin/env python3
"""Zeichnet die Bilder fürs GitHub-Profil, jeweils hell und dunkel.

  assets/banner-<thema>.svg            Name und vier Wachstumsstadien
  assets/projekte/<repo>-<thema>.svg   Projektkarten mit Logo (scripts/logos), Version von GitHub
  assets/aktivitaet-<thema>.svg        Contribution-Graph, der beim Laden aufgeht und reift

Gestaltung wie in Quitt: flache Formen, keine Verläufe, keine Schatten, Fraunces und
Source Sans 3. Die Schriften werden als Teilmenge eingebettet, nur mit den Zeichen im Bild.

  pip install fonttools
  GITHUB_TOKEN=$(gh auth token) python3 scripts/hof.py
"""
from __future__ import annotations

import base64
import bisect
import io
import json
import os
import time
import urllib.error
import urllib.request
from xml.sax.saxutils import escape

from fontTools import subset
from fontTools.ttLib import TTFont

USER = "BenjaminBiber"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
FONTS = os.path.join(ROOT, "scripts", "fonts")
LOGOS = os.path.join(ROOT, "scripts", "logos")   # Logos aus den Repos, Dateiname = Repo in Kleinbuchstaben

# Farben aus Quitt (ui/theme/Color.kt)
THEMEN = {
    "dunkel": dict(flaeche="#1B2119", hoch="#2F372B", text="#F0F3EB", leise="#ABB4A2",
                   akzent="#F6D33C", akzent_text="#F6D33C", korn="#F6D33C", korn_gruen="#B5C46A", acker="#36432F", blatt="#7FA66A", stiel="#6B4A1E", halm="#C9A93A",
                   gruen=["#2F372B", "#3E5634", "#56774A", "#6F9A5E", "#93C27C"]),
    "hell": dict(flaeche="#F1F5EC", hoch="#DCE3D4", text="#161A14", leise="#525C4A",
                 akzent="#F0C419", akzent_text="#6F5600", korn="#DBA60C", korn_gruen="#8FA33A", acker="#D2DEC4", blatt="#4C7A3A", stiel="#6B4A1E", halm="#B08A1E",
                 gruen=["#DCE3D4", "#B9D3A6", "#8DB673", "#62944B", "#3F6E2E"]),
}

SCHRIFTEN = {
    "F": ("Fraunces", "Fraunces-Bold.ttf", "Fraunces, Georgia, serif", 700),
    "S": ("Source Sans 3", "SourceSans3-Regular.ttf",
          "'Source Sans 3', -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif", 400),
}

# Reihenfolge wie im README. Texte hier pflegen, die Version kommt von GitHub.
PROJEKTE = [
    dict(repo="4Cows", datei="meadow", name="Meadow", text="Herdenmanagement für Rinderbetriebe",
         stack=".NET · MariaDB · Docker"),
    dict(repo="EasyEntry", name="EasyEntry", text="Torsteuerung per App auf Basis von ESP32", stack="ESP32 · Android"),
    dict(repo="Nexus", name="Nexus", text="Kanban-Board für Claude-Code-Sessions", stack="Rust · Tauri · React"),
    dict(repo="Mitschnitt", name="Mitschnitt", text="KI-Nachrichten als persönlicher Podcast", stack="C# · Avalonia"),
    dict(repo="Quitt", name="Quitt", text="Offline-App für geteilte Ausgaben", stack="Kotlin · Compose"),
    dict(repo="coffe-buddy", name="Coffee Buddy", text="Pausen-Einladungen für Teams", stack="WPF · SignalR"),
]


# ---------------------------------------------------------------- GitHub

def api(url: str, body: dict | None = None):
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "hof-profil"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    for versuch in range(3):   # GitHub antwortet ab und zu nicht, dann kurz warten und noch einmal
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError):
            if versuch == 2:
                raise
            time.sleep(5 * (versuch + 1))


def letzte_version(repo: str) -> str | None:
    try:
        # Entwürfe stehen oben in der Liste und haben kein Datum: nur veröffentlichte zählen.
        rel = api(f"https://api.github.com/repos/{USER}/{repo}/releases?per_page=30")
    except urllib.error.HTTPError:
        return None
    rel = [r for r in rel if not r["draft"] and r.get("published_at")]
    return max(rel, key=lambda r: r["published_at"])["tag_name"] if rel else None


def kalender() -> dict:
    q = """query($login: String!) { user(login: $login) { contributionsCollection {
        contributionCalendar { totalContributions weeks { contributionDays {
          date weekday contributionCount contributionLevel } } } } } }"""
    res = api("https://api.github.com/graphql", {"query": q, "variables": {"login": USER}})
    if "errors" in res:
        raise SystemExit(f"GraphQL-Fehler: {res['errors']}")
    return res["data"]["user"]["contributionsCollection"]["contributionCalendar"]


# ---------------------------------------------------------------- SVG-Grundlagen

_fonts: dict[str, TTFont] = {}


def textbreite(schrift: str, inhalt: str, groesse: float) -> float:
    if schrift not in _fonts:
        _fonts[schrift] = TTFont(os.path.join(FONTS, SCHRIFTEN[schrift][1]))
    font = _fonts[schrift]
    cmap, hmtx = font.getBestCmap(), font["hmtx"]
    einheiten = sum(hmtx[cmap.get(ord(z), ".notdef")][0] for z in inhalt)
    return einheiten / font["head"].unitsPerEm * groesse


def logo(datei: str, x: float, y: float, groesse: float) -> str:
    for endung, mime in ((".svg", "image/svg+xml"), (".png", "image/png")):
        pfad = os.path.join(LOGOS, datei + endung)
        if os.path.exists(pfad):
            with open(pfad, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            return (f'<image x="{x}" y="{y}" width="{groesse}" height="{groesse}" '
                    f'href="data:{mime};base64,{b64}"/>')
    return ""


def schriftschnitt(kuerzel: str, zeichen: set[str]) -> str:
    name, datei, _, _ = SCHRIFTEN[kuerzel]
    font = TTFont(os.path.join(FONTS, datei))
    opt = subset.Options()
    opt.flavor = "woff"
    opt.hinting = False
    sub = subset.Subsetter(options=opt)
    sub.populate(text="".join(sorted(zeichen)))
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face {{ font-family: '{name}'; src: url(data:font/woff;base64,{b64}) format('woff'); }}"


class Bild:
    def __init__(self, w: int, h: int, titel: str, x0: float = 0):
        self.w, self.h, self.titel, self.x0 = w, h, titel, x0
        self.teile: list[str] = []
        self.css: list[str] = []
        self.zeichen: dict[str, set[str]] = {k: set() for k in SCHRIFTEN}

    def __iadd__(self, teil: str):
        self.teile.append(teil)
        return self

    def text(self, schrift: str, x: float, y: float, inhalt: str, groesse: float, farbe: str,
             anker: str = "start") -> None:
        self.zeichen[schrift].update(inhalt)
        self.teile.append(f'<text class="{schrift}" x="{x}" y="{y}" font-size="{groesse}" fill="{farbe}" '
                          f'text-anchor="{anker}">{escape(inhalt)}</text>')

    def speichern(self, pfad: str) -> None:
        css = [schriftschnitt(k, z) for k, z in self.zeichen.items() if z]
        css += [f".{k} {{ font-family: {fam}; font-weight: {gew}; }}" for k, (_, _, fam, gew) in SCHRIFTEN.items()]
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{self.x0} 0 {self.w} {self.h}" width="{self.w}" '
               f'height="{self.h}" role="img" aria-label="{escape(self.titel)}">\n'
               f'<title>{escape(self.titel)}</title>\n<style>\n' + "\n".join(css + self.css) + "\n</style>\n"
               + "\n".join(self.teile) + "\n</svg>\n")
        os.makedirs(os.path.dirname(pfad), exist_ok=True)
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(svg)


# ---------------------------------------------------------------- Pflanzen

# Blatt aus Quitt (docs/design.md), Ansatz auf 0/0 verschoben
BLATT = "M0 0C1.5 -8.5 10 -13 19 -11C17 -3 8.5 2 0 0Z"


def blatt(y: float, s: float, links: bool, farbe: str) -> str:
    return f'<path d="{BLATT}" fill="{farbe}" transform="translate(0 {y}) scale({-s if links else s} {s})"/>'


def pflanze(stufe: int, t: dict) -> str:
    """Pflanze mit Fußpunkt auf 0/0."""
    if stufe == 0:
        return f'<ellipse cx="0" cy="-5" rx="8" ry="6.5" fill="{t["stiel"]}"/>'
    if stufe == 1:
        return (f'<path d="M0 0V-20" stroke="{t["blatt"]}" stroke-width="3" stroke-linecap="round"/>'
                + blatt(-17, .8, True, t["blatt"]) + blatt(-20, .95, False, t["blatt"]))
    if stufe == 2:
        return (f'<path d="M0 0V-58" stroke="{t["blatt"]}" stroke-width="3.2" stroke-linecap="round"/>'
                + blatt(-14, 1.05, False, t["blatt"]) + blatt(-27, 1, True, t["blatt"])
                + blatt(-41, .9, False, t["blatt"]) + blatt(-53, .72, True, t["blatt"]))
    koerner = "".join(
        f'<ellipse cx="{s * 4.2}" cy="{y}" rx="4.4" ry="7" fill="{t["akzent"]}" transform="rotate({s * 24} {s * 4.2} {y})"/>'
        for y in (-77, -86, -95, -104, -113) for s in (-1, 1))
    return (f'<path d="M0 0V-76" stroke="{t["halm"]}" stroke-width="3.2" stroke-linecap="round"/>'
            + blatt(-16, 1.05, True, t["blatt"]) + blatt(-31, .95, False, t["blatt"])
            + koerner + f'<ellipse cx="0" cy="-121" rx="3.8" ry="6.4" fill="{t["akzent"]}"/>')


# ---------------------------------------------------------------- Banner

def banner(thema: str, t: dict) -> None:
    b = Bild(1200, 300, "Benjamin Biber – Softwareentwicklung, Landwirtschaft und IT")
    b.css += [
        ".w { transform-box: fill-box; transform-origin: 50% 100%; "
        "animation: wachsen .9s cubic-bezier(.2,.9,.3,1.15) both; }",
        "@keyframes wachsen { from { transform: scale(0) } to { transform: scale(1) } }",
        ".wiegen { transform-box: fill-box; transform-origin: 50% 100%; "
        "animation: wiegen 6s ease-in-out 1.6s infinite; }",
        "@keyframes wiegen { 0%, 100% { transform: rotate(0) } 30% { transform: rotate(2.5deg) } "
        "70% { transform: rotate(-2deg) } }",
        "@media (prefers-reduced-motion: reduce) { .w, .wiegen { animation: none } }",
    ]
    b += f'<rect width="1200" height="300" rx="26" fill="{t["flaeche"]}"/>'
    b.text("F", 70, 150, "Benjamin Biber", 80, t["text"])
    b.text("S", 74, 198, "Softwareentwicklung · Landwirtschaft & IT", 26, t["leise"])
    b += f'<rect x="700" y="240" width="456" height="10" rx="5" fill="{t["hoch"]}"/>'
    for i, x in enumerate((764, 880, 996, 1104)):
        innen = pflanze(i, t)
        if i == 3:
            innen = f'<g class="wiegen">{innen}</g>'
        b += (f'<g transform="translate({x} 240) scale(1.45)">'
              f'<g class="w" style="animation-delay:{.15 + i * .25:.2f}s">{innen}</g></g>')
    b.speichern(os.path.join(ASSETS, f"banner-{thema}.svg"))


# ---------------------------------------------------------------- Projektkarten

ABSTAND = 24   # zwischen zwei Karten einer Reihe

def datei(p: dict) -> str:
    """Dateiname für Karte und Logo, ohne Endung."""
    return p.get("datei", p["repo"].lower())


def karte(p: dict, tag: str | None, links: bool, thema: str, t: dict) -> None:
    """Zwei Karten stehen im README je 50 % breit nebeneinander. Der Abstand dazwischen steckt als
    durchsichtiger Rand im Bild: bei der linken Karte rechts, bei der rechten links, je ABSTAND / 2.
    So bleiben die Außenkanten bündig mit Banner und Aktivität."""
    W, H, rand, tx = 410, 150, 28, 100
    b = Bild(W + ABSTAND // 2, H + 6, f'{p["name"]}: {p["text"]}', 0 if links else -ABSTAND // 2)
    b += f'<rect width="{W}" height="{H}" rx="26" fill="{t["flaeche"]}"/>'
    b += logo(datei(p), rand, rand, 56)
    b.text("F", tx, 58, p["name"], 26, t["text"])
    groesse = 15.0
    while textbreite("S", p["text"], groesse) > W - rand - tx and groesse > 12:
        groesse -= .5
    b.text("S", tx, 84, p["text"], groesse, t["leise"])
    b.text("S", rand, 124, p["stack"], 14, t["leise"])
    if tag:
        b.text("F", W - rand, 124, tag, 20, t["akzent_text"], "end")
    b.speichern(os.path.join(ASSETS, "projekte", f'{datei(p)}-{thema}.svg'))


# ---------------------------------------------------------------- Aktivität

MONATE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
MONATE_LANG = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
               "Oktober", "November", "Dezember"]


KLEINBLATT = "M0 0C-.14 -.42 -.6 -.68 -1 -.6C-.88 -.2 -.45 .05 0 0Z"   # Blatt der Länge 1, nach links oben


def kleinblatt(y: float, laenge: float, links: bool, farbe: str) -> str:
    sx = laenge if links else -laenge
    return f'<path d="{KLEINBLATT}" fill="{farbe}" transform="translate(0 {y}) scale({sx} {laenge})"/>'


def feldpflanzen(t: dict) -> str:
    """Pflanzen für die Kästchen, Fußpunkt 0/0, höchstens 13 px hoch, damit sie im Kästchen bleiben: p1 Keimling, p2 junge Pflanze,
    p3 grüne Ähre, p4 reifende Ähre (Körner in currentColor, damit sie per CSS reifen können)."""
    g = t["blatt"]

    def stiel(h: float) -> str:
        return f'<path d="M0 0V-{h}" stroke="{g}" stroke-width="1.3" stroke-linecap="round"/>'

    def aehre(id_: str, korn: str) -> str:
        koerner = "".join(
            f'<ellipse cx="{s_ * 1.1}" cy="{y}" rx="1.1" ry="1.5" transform="rotate({s_ * 22} {s_ * 1.1} {y})"/>'
            for y in (-6.6, -8.4, -10.2) for s_ in (-1, 1))
        return (f'<g id="{id_}">{stiel(5.8)}{kleinblatt(-2.2, 4, True, g)}'
                f'<g fill="{korn}">{koerner}<ellipse cx="0" cy="-11.6" rx=".95" ry="1.25"/></g></g>')

    return (f'<g id="p1">{stiel(3.2)}{kleinblatt(-3, 4.2, True, g)}{kleinblatt(-3, 4.6, False, g)}</g>'
            f'<g id="p2">{stiel(9)}{kleinblatt(-2.6, 4, True, g)}{kleinblatt(-5.4, 4.4, False, g)}'
            f'{kleinblatt(-8.2, 3.6, True, g)}</g>'
            + aehre("p3", t["korn_gruen"]) + aehre("p4", "currentColor"))


def aktivitaet(cal: dict, thema: str, t: dict) -> None:
    """Contribution-Graph als Raster von Ackerkästchen mit etwas Luft zwischen den Reihen. Jeder Tag mit Beiträgen trägt eine Pflanze, je mehr
    Beiträge, desto weiter gewachsen: Keimling, junge Pflanze, grüne Ähre, reife Ähre. Beim Laden wachsen die
    Pflanzen von links nach rechts, die stärksten Tage reifen danach zu Gold, und alle neun Sekunden zieht
    eine leichte Windwelle über das Feld."""
    weeks = cal["weeks"]
    C, SX, SY = 14, 16, 22              # Kästchen, Spalten- und Reihenabstand
    GROESSE = 1.5                       # Pflanzen wachsen über ihr Kästchen hinaus in die Lücke darüber
    gx, gy = 40, 134
    W = gx * 2 + len(weeks) * SX - (SX - C)
    H = gy + 7 * SY - (SY - C) + 32
    tage = [d for week in weeks for d in week["contributionDays"]]
    top = max(tage, key=lambda d: d["contributionCount"])
    datum = f'{int(top["date"][8:10])}. {MONATE_LANG[int(top["date"][5:7]) - 1]} {top["date"][:4]}'
    total = f'{cal["totalContributions"]:,}'.replace(",", ".")
    b = Bild(W, H, f"{total} Beiträge in den letzten zwölf Monaten. Stärkster Tag: {datum} "
                   f"mit {top['contributionCount']} Beiträgen.")
    b.css += [
        ".z { transform-box: fill-box; transform-origin: 50% 100%; "
        "animation: aufgehen .6s cubic-bezier(.2,.9,.3,1.3) both; }",
        ".z.r { animation: aufgehen .6s cubic-bezier(.2,.9,.3,1.3) both, reifen .8s ease-out both; }",
        "@keyframes aufgehen { from { transform: scale(0) } to { transform: scale(1) } }",
        f"@keyframes reifen {{ from {{ color: {t['korn_gruen']} }} to {{ color: {t['korn']} }} }}",
        ".wind { transform-box: fill-box; transform-origin: 50% 100%; animation: wind 9s ease-in-out infinite; }",
        "@keyframes wind { 0%, 15%, 100% { transform: rotate(0) } 5% { transform: rotate(9deg) } "
        "10% { transform: rotate(-4deg) } }",
        "@media (prefers-reduced-motion: reduce) { .z, .z.r, .wind { animation: none } }",
    ]
    b += f'<rect width="{W}" height="{H}" rx="26" fill="{t["flaeche"]}"/>'
    b += f'<defs>{feldpflanzen(t)}</defs>'
    b.text("S", gx, 44, "Beiträge in den letzten zwölf Monaten", 15, t["leise"])
    b.text("F", gx, 88, total, 38, t["text"])
    b.text("S", W - gx, 44, f"Stärkster Tag, {datum}", 15, t["leise"], "end")
    b.text("F", W - gx, 88, str(top["contributionCount"]), 38, t["akzent_text"], "end")

    # Stufe nach Rang unter den aktiven Tagen, je ein Viertel. GitHubs eigene Stufen richten sich nach dem
    # Maximum, ein einzelner Ausreißer drückt sonst fast alle Tage auf Stufe 1.
    aktiv = sorted(d["contributionCount"] for d in tage if d["contributionCount"])

    def stufe(n: int) -> int:
        return 0 if not n else 1 + min(3, bisect.bisect_left(aktiv, n) * 4 // len(aktiv))

    leer, bestellt, pflanzen = [], [], []
    for w, week in enumerate(weeks):
        for day in week["contributionDays"]:
            x, y = gx + w * SX, gy + day["weekday"] * SY
            lvl = stufe(day["contributionCount"])
            (bestellt if lvl else leer).append(f'<rect x="{x}" y="{y}" width="{C}" height="{C}" rx="3"/>')
            if not lvl:
                continue
            wachsen = .25 + w * .024 + day["weekday"] * .03
            wind = f'<g class="wind" style="animation-delay:{3 + w * .04:.2f}s"><use href="#p{lvl}"/></g>'
            if lvl == 4:
                z = (f'<g class="z r" color="{t["korn"]}" '
                     f'style="animation-delay:{wachsen:.3f}s,{wachsen + .8:.3f}s">{wind}</g>')
            else:
                z = f'<g class="z" style="animation-delay:{wachsen:.3f}s">{wind}</g>'
            pflanzen.append(f'<g transform="translate({x + C / 2} {y + C - 2}) scale({GROESSE})">{z}</g>')
        erster = next((d["date"] for d in week["contributionDays"] if d["date"].endswith("-01")), None)
        if erster and w < len(weeks) - 2:
            b.text("S", gx + w * SX, gy - 18, MONATE[int(erster[5:7]) - 1], 12, t["leise"])
    b += f'<g fill="{t["hoch"]}">{"".join(leer)}</g><g fill="{t["acker"]}">{"".join(bestellt)}</g>'
    tx = gx + [w for w, week in enumerate(weeks) if top in week["contributionDays"]][0] * SX
    b += (f'<rect x="{tx - 1}" y="{gy + top["weekday"] * SY - 1}" width="{C + 2}" height="{C + 2}" rx="4" '
          f'fill="none" stroke="{t["akzent"]}" stroke-width="1.5"/>')
    b += "".join(pflanzen)
    b.speichern(os.path.join(ASSETS, f"aktivitaet-{thema}.svg"))


# ---------------------------------------------------------------- los

if __name__ == "__main__":
    versionen = {p["repo"]: letzte_version(p["repo"]) for p in PROJEKTE}
    cal = kalender()
    for thema, t in THEMEN.items():
        banner(thema, t)
        for i, p in enumerate(PROJEKTE):
            karte(p, versionen[p["repo"]], i % 2 == 0, thema, t)
        aktivitaet(cal, thema, t)
    print("Versionen:", ", ".join(f"{k} {v or '–'}" for k, v in versionen.items()))
    print("Beiträge:", cal["totalContributions"])
