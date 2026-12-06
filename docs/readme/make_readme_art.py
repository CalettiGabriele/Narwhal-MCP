"""Genera le illustrazioni animate del README dai dati REALI del server (veliero di esempio, paratia NW80-PA-002).

    uv run python docs/readme/make_readme_art.py

Produce in docs/readme/: hero-{light,dark}.svg, flow-{light,dark}.svg, sheet-{light,dark}.svg.
Le animazioni sono CSS dentro l'SVG (funzionano nelle <img> di GitHub) e rispettano prefers-reduced-motion.
"""

import math
import os
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

THEMES = {
    "light": dict(bg="#F2F0EA", ink="#0F2233", sub="#5B6672", faint="#8C96A0", panel="#0F2233", pline="#B9C9D8",
                  pdim="#5D7489", acc="#E8590C", grid="#0F2233", card="#FFFFFF", cardb="#DEDBD3", paper="#FFFFFF",
                  sline="#0F2233", squote="#1F5FA8", sbozza="#C0392B", chip="#E9E6DE"),
    "dark": dict(bg="#0D1216", ink="#E6EBEF", sub="#93A0AC", faint="#5E6B77", panel="#16212C", pline="#9FB3C6",
                 pdim="#6D8398", acc="#FF7A33", grid="#FFFFFF", card="#141B21", cardb="#26313A", paper="#151C22",
                 sline="#DCE3E9", squote="#7FB2FF", sbozza="#FF7B6B", chip="#1B252E"),
}
SANS = "ui-sans-serif, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, 'SF Mono', Menlo, Consolas, monospace"
GRAIN = ('<filter id="grain" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" baseFrequency=".85" '
         'numOctaves="2" stitchTiles="stitch"/><feColorMatrix type="saturate" values="0"/><feComponentTransfer>'
         '<feFuncA type="table" tableValues="0 0.08"/></feComponentTransfer></filter>')
REDUCED = "@media (prefers-reduced-motion: reduce){*{animation:none!important}}"


# --- dati reali dal server --------------------------------------------------------------------------------------------
def real_data():
    home = Path(tempfile.mkdtemp(prefix="narwhal-art-"))
    os.environ["NARWHAL_HOME"] = str(home)
    os.environ["NARWHAL_DOWNLOADS"] = str(home / "dl")
    from narwhal_mcp.services.narwhal import Narwhal

    n = Narwhal()
    n.open_project(str(home / "p"), None, None)
    n.import_model(str(ROOT / "samples" / "veliero_8m_nw80.3dm"))
    n.set_sheet_defaults("G. Caletti", "NW80 / 2026")
    edges, _key = n.model_edges()
    (part,) = n.find_objects(name="stagna sala")["objects"]
    info = n.engine.plate_info(n.project.get_objects([part["id"]]), n.project.derived)[0]
    look, up = n._view_vectors(info["normal"])
    flat = n.engine.view(n.project.get_objects([part["id"]]), n.project.derived, look, up, False)
    search = n.search_parts("paratia stagna della sala macchine con la porta")
    verify = n.verify_part(codice="NW80-PA-002")
    res = n.quick_sheet(codice="NW80-PA-002")
    scene, report = n._compose(n.project.sheet(res["sheet_id"]))
    return {"edges": edges, "part": part["id"], "flat": [pl.points for pl in flat.lines["visible"]], "search": search,
            "verify": verify, "sheet": res, "scene": scene, "report": report}


# --- utilità ------------------------------------------------------------------------------------------------------------
def project_iso(p, az=-45.0, el=28.0):
    a, e = math.radians(az), math.radians(el)
    r = (-math.sin(a), math.cos(a), 0.0)
    c = (math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))
    u = (c[1] * r[2] - c[2] * r[1], c[2] * r[0] - c[0] * r[2], c[0] * r[1] - c[1] * r[0])
    return (sum(p[i] * r[i] for i in range(3)), sum(p[i] * u[i] for i in range(3)))


def fit(polys, box, flip=True):
    """Scala e centra polilinee 2D nel riquadro (x, y, w, h); y verso il basso come in SVG."""
    xs = [x for pl in polys for x, _ in pl]
    ys = [y for pl in polys for _, y in pl]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    bx, by, bw, bh = box
    s = min(bw / (x1 - x0), bh / (y1 - y0))
    ox, oy = bx + (bw - (x1 - x0) * s) / 2, by + (bh - (y1 - y0) * s) / 2

    def tf(p):
        return (ox + (p[0] - x0) * s, oy + ((y1 - p[1]) if flip else (p[1] - y0)) * s)
    return tf, s


def d_of(pts, closed=False):
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + (" Z" if closed else "")


def svg_open(w, h, title, style):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="{escape(title)}"><title>{escape(title)}</title><defs>{GRAIN}</defs><style>{style}{REDUCED}</style>')


def text(x, y, s, size, fill, family=SANS, weight=400, anchor="start", cls="", ls=0.0, extra=""):
    c = f' class="{cls}"' if cls else ""
    spacing = f' letter-spacing="{ls}"' if ls else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}"{spacing}{c}{extra}>{escape(s)}</text>')


def mark(x, y, h, fill):
    from narwhal_mcp.server.ui.brand import mark_path

    s = h / 64.0
    return f'<g transform="translate({x} {y}) scale({s:.4f})"><path fill="{fill}" d="{mark_path()}"/></g>'


# --- 1. hero: dal modello 3D alla tavola -----------------------------------------------------------------------------
def hero(data, t):
    W, H = 1280, 440
    P = (712, 40, 528, 360)    # pannello
    inner = (P[0] + 34, P[1] + 56, P[2] - 68, P[3] - 118)
    wire, hl = [], []
    for o in data["edges"]:
        for L in o["lines"]:
            pts = [project_iso((L[i], L[i + 1], L[i + 2])) for i in range(0, len(L), 3)]
            (hl if o["id"] == data["part"] else wire).append(pts)
    tf, _s = fit(wire + hl, inner)
    # piano di sezione all'ordinata 4 (x = 3200)
    plane = [tf(project_iso(p)) for p in ((3200, -1500, -250), (3200, 1500, -250), (3200, 1500, 1850), (3200, -1500, 1850))]
    ftf, _fs = fit(data["flat"], (inner[0] + 40, inner[1] + 6, inner[2] - 80, inner[3] - 30))
    flat = [[ftf(p) for p in pl] for pl in data["flat"]]
    fx = [x for pl in flat for x, _ in pl]
    fy = [y for pl in flat for _, y in pl]
    fx0, fx1, fy0, fy1 = min(fx), max(fx), min(fy), max(fy)
    T = 12
    style = (
        f".w{{stroke-dasharray:1;stroke-dashoffset:1;animation:wd {T}s ease-in-out infinite}}"
        "@keyframes wd{0%{stroke-dashoffset:1;opacity:1}24%{stroke-dashoffset:0;opacity:1}46%{opacity:1}54%,100%{stroke-dashoffset:0;opacity:0}}"
        f".h{{opacity:0;animation:hd {T}s ease-in-out infinite}}"
        "@keyframes hd{0%,24%{opacity:0}30%,48%{opacity:1}56%,100%{opacity:0}}"
        f".pl{{opacity:0;animation:pd {T}s ease-in-out infinite}}"
        "@keyframes pd{0%,24%{opacity:0}31%,44%{opacity:.22}52%,100%{opacity:0}}"
        f".f{{stroke-dasharray:1;stroke-dashoffset:1;animation:fd {T}s ease-in-out infinite}}"
        "@keyframes fd{0%,54%{stroke-dashoffset:1;opacity:1}72%{stroke-dashoffset:0}93%{stroke-dashoffset:0;opacity:1}99%,100%{opacity:0}}"
        f".q{{opacity:0;animation:qd {T}s ease-in-out infinite}}"
        "@keyframes qd{0%,73%{opacity:0}79%,93%{opacity:1}99%,100%{opacity:0}}"
        f".l1{{animation:l1 {T}s steps(1,end) infinite}}@keyframes l1{{0%,26%{{opacity:1}}26.1%,100%{{opacity:0}}}}"
        f".l2{{opacity:0;animation:l2 {T}s steps(1,end) infinite}}@keyframes l2{{0%,26%{{opacity:0}}26.1%,54%{{opacity:1}}54.1%,100%{{opacity:0}}}}"
        f".l3{{opacity:0;animation:l3 {T}s steps(1,end) infinite}}@keyframes l3{{0%,54%{{opacity:0}}54.1%,99%{{opacity:1}}99.1%,100%{{opacity:0}}}}"
        f".cur{{animation:cu 1s steps(1,end) infinite}}@keyframes cu{{0%,50%{{opacity:1}}50.1%,100%{{opacity:0}}}}"
        f".ldot{{animation:ld {T}s ease-in-out infinite;transform-origin:center;transform-box:fill-box}}"
        "@keyframes ld{0%,100%{opacity:.35}50%{opacity:1}}"
    )
    o = [svg_open(W, H, "Narwhal MCP — dal modello 3D alla tavola d'officina, senza Rhino", style)]
    o.append(f'<rect width="{W}" height="{H}" fill="{t["bg"]}"/><rect width="{W}" height="{H}" filter="url(#grain)"/>')
    # testo
    o.append(text(48, 74, "SHIP & YACHT PRODUCTION DRAWINGS  ·  MCP SERVER", 12, t["sub"], MONO, 500, ls=2.4))
    o.append(mark(46, 104, 62, t["ink"]))
    o.append(text(186, 156, "narwhal", 84, t["ink"], SANS, 800, ls=-3))
    o.append(text(186 + 316, 156, "mcp", 84, t["acc"], SANS, 800, ls=-3))
    o.append(text(50, 214, "Dal modello 3D alla tavola d'officina,", 22, t["ink"]))
    o.append(text(50, 244, "chiedendolo in chat. Senza Rhino.", 22, t["ink"]))
    o.append(f'<rect x="50" y="272" width="190" height="3" fill="{t["ink"]}"/>')
    o.append(f'<rect x="50" y="300" width="10" height="10" fill="{t["acc"]}"/>')
    o.append(text(70, 309, "STEP · 3DM · STL · OBJ · DXF  →  PDF · DXF · SVG · XLSX", 12, t["sub"], MONO, 500, ls=1.6))
    o.append(text(50, 338, "WINDOWS · MACOS · LINUX  ·  OPENCASCADE  ·  FASTMCP", 12, t["faint"], MONO, 500, ls=1.6))
    o.append(text(50, 392, "Ogni tavola esce in BOZZA finché una persona non la approva.", 13, t["sub"], SANS, 400))
    # pannello
    o.append(f'<rect x="{P[0]}" y="{P[1]}" width="{P[2]}" height="{P[3]}" rx="3" fill="{t["panel"]}"/>')
    o.append(f'<rect x="{P[0]}" y="{P[1]}" width="{P[2]}" height="{P[3]}" rx="3" filter="url(#grain)"/>')
    for gx in range(P[0] + 16, P[0] + P[2], 24):
        o.append(f'<line x1="{gx}" y1="{P[1]}" x2="{gx}" y2="{P[1] + P[3]}" stroke="#FFFFFF" stroke-opacity=".04"/>')
    for gy in range(P[1] + 16, P[1] + P[3], 24):
        o.append(f'<line x1="{P[0]}" y1="{gy}" x2="{P[0] + P[2]}" y2="{gy}" stroke="#FFFFFF" stroke-opacity=".04"/>')
    o.append(text(P[0] + 20, P[1] + 30, "veliero_8m_nw80.3dm", 11, "#FFFFFF", MONO, 500, ls=1))
    o.append(f'<circle class="ldot" cx="{P[0] + P[2] - 24}" cy="{P[1] + 26}" r="4" fill="{t["acc"]}"/>')
    o.append(f'<g class="l1">{text(P[0] + P[2] - 36, P[1] + 30, "MODELLO 3D · 51 PEZZI", 11, "#FFFFFF", MONO, 500, "end", ls=1.4)}</g>')
    o.append(f'<g class="l2">{text(P[0] + P[2] - 36, P[1] + 30, "SEZIONE · ORDINATA 4", 11, "#FFFFFF", MONO, 500, "end", ls=1.4)}</g>')
    o.append(f'<g class="l3">{text(P[0] + P[2] - 36, P[1] + 30, "TAVOLA · 1:20 · BOZZA", 11, "#FFFFFF", MONO, 500, "end", ls=1.4)}</g>')
    o.append(f'<path class="pl" d="{d_of(plane, True)}" fill="{t["acc"]}"/>')
    o.append(f'<g fill="none" stroke="{t["pline"]}" stroke-width="1" stroke-linejoin="round">'
             + "".join(f'<path class="w" pathLength="1" d="{d_of([tf(p) for p in pl])}"/>' for pl in wire) + "</g>")
    o.append(f'<g class="h" fill="none" stroke="{t["acc"]}" stroke-width="2.2" stroke-linejoin="round">'
             + "".join(f'<path d="{d_of([tf(p) for p in pl])}"/>' for pl in hl) + "</g>")
    o.append('<g fill="none" stroke="#FFFFFF" stroke-width="1.6" stroke-linejoin="round">'
             + "".join(f'<path class="f" pathLength="1" d="{d_of(pl)}"/>' for pl in flat) + "</g>")
    q = [f'<line x1="{fx0}" y1="{fy1 + 18}" x2="{fx1}" y2="{fy1 + 18}" stroke="{t["pline"]}"/>',
         f'<line x1="{fx0 - 18}" y1="{fy0}" x2="{fx0 - 18}" y2="{fy1}" stroke="{t["pline"]}"/>',
         text((fx0 + fx1) / 2, fy1 + 33, "2651", 12, t["pline"], MONO, 500, "middle"),
         text(fx0 - 24, (fy0 + fy1) / 2, "1677", 12, t["pline"], MONO, 500, "middle",
              extra=f' transform="rotate(-90 {fx0 - 24:.1f} {(fy0 + fy1) / 2:.1f})"'),
         text((fx0 + fx1) / 2 + 4, (fy0 + fy1) / 2 - 6, "R1 · 560×1100", 11, t["acc"], MONO, 600, "middle"),
         text(fx0 + 6, fy0 - 10, "A1–A3 Ø25   N1–N2 Ø40", 11, t["acc"], MONO, 600)]
    o.append(f'<g class="q">{"".join(q)}</g>')
    o.append(f'<line x1="{P[0] + 20}" y1="{P[1] + P[3] - 44}" x2="{P[0] + P[2] - 20}" y2="{P[1] + P[3] - 44}" stroke="#FFFFFF" stroke-opacity=".15"/>')
    o.append(text(P[0] + 20, P[1] + P[3] - 20, "› fammi la tavola della paratia stagna della sala macchine", 12, "#FFFFFF", MONO, 400))
    o.append(f'<rect class="cur" x="{P[0] + 470}" y="{P[1] + P[3] - 31}" width="7" height="14" fill="{t["acc"]}"/>')
    o.append("</svg>")
    return "".join(o)


# --- 2. flow: dalla frase al PDF --------------------------------------------------------------------------------------
def flow(data, t):
    W, H = 1280, 520
    T = 14
    words = "Fammi la tavola della paratia stagna della sala macchine, da dare agli operai.".split()
    m = data["search"]["matches"][0]
    v = data["verify"]["parts"][0]
    holes = data["sheet"]["holes"]
    steps = [
        ("search_parts", f"1 candidato netto · {m['codice']}", "«stagna» in nome · «sala» in nome · «porta» in note"),
        ("verify_part", "pronto per l'officina", "spessore 6 mm = modello · fori e note coerenti"),
        ("quick_sheet", f"vista principale · {data['sheet']['scale']} · A3", holes.replace("rettangolare ", "")),
        ("export_sheet", "PDF + DXF · copia in Download", "link locale 127.0.0.1 · PDF allegato"),
    ]
    style = []
    for i in range(len(words)):
        a = 1 + i * 1.3
        style.append(f".wd{i}{{fill-opacity:0;animation:w{i} {T}s steps(1,end) infinite}}@keyframes w{i}{{0%,{a:.1f}%{{fill-opacity:0}}{a + .1:.1f}%,95%{{fill-opacity:1}}95.1%,100%{{fill-opacity:0}}}}")
    for i in range(4):
        a = 22 + i * 13
        style.append(f".s{i}{{animation:s{i} {T}s ease-out infinite}}@keyframes s{i}{{0%,{a}%{{opacity:.35}}{a + 3}%,95%{{opacity:1}}100%{{opacity:.35}}}}")
        style.append(f".d{i}{{animation:d{i} {T}s steps(1,end) infinite}}@keyframes d{i}{{0%,{a + 6}%{{opacity:0}}{a + 6.1}%,95%{{opacity:1}}95.1%,100%{{opacity:0}}}}")
        style.append(f".c{i}{{stroke-dasharray:1;stroke-dashoffset:1;animation:c{i} {T}s ease-in-out infinite}}@keyframes c{i}{{0%,{a + 7}%{{stroke-dashoffset:1}}{a + 10}%,95%{{stroke-dashoffset:0}}100%{{stroke-dashoffset:1}}}}")
    style.append(f".res{{opacity:0;animation:rs {T}s ease-out infinite}}@keyframes rs{{0%,74%{{opacity:0;transform:translateY(10px)}}80%,95%{{opacity:1;transform:translateY(0)}}100%{{opacity:0}}}}")
    style.append(f".rep{{opacity:0;animation:rp {T}s ease-out infinite}}@keyframes rp{{0%,82%{{opacity:0}}86%,95%{{opacity:1}}100%{{opacity:0}}}}")
    style.append(f".rl{{stroke-dasharray:1;stroke-dashoffset:1;animation:rl {T}s ease-in-out infinite}}@keyframes rl{{0%,76%{{stroke-dashoffset:1}}84%,95%{{stroke-dashoffset:0}}100%{{stroke-dashoffset:1}}}}")
    o = [svg_open(W, H, "Da una frase in chat al PDF per l'officina: ricerca, verifica, tavola, esportazione", "".join(style))]
    o.append(f'<rect width="{W}" height="{H}" fill="{t["bg"]}"/><rect width="{W}" height="{H}" filter="url(#grain)"/>')
    o.append(text(40, 46, "((01))  UNA FRASE", 12, t["sub"], MONO, 600, ls=2))
    o.append(text(452, 46, "((02))  QUATTRO TOOL, IN AUTOMATICO", 12, t["sub"], MONO, 600, ls=2))
    o.append(text(898, 46, "((03))  LA TAVOLA", 12, t["sub"], MONO, 600, ls=2))
    # bolla utente con parole
    o.append(f'<rect x="40" y="72" width="372" height="150" rx="14" fill="{t["card"]}" stroke="{t["cardb"]}"/>')
    o.append(text(60, 100, "TU", 11, t["faint"], MONO, 600, ls=2))
    lines, cur = [], []
    for i, w in enumerate(words):      # a capo a ~30 caratteri; ogni parola è un tspan che appare a tempo
        if cur and sum(len(words[j]) + 1 for j in cur) + len(w) > 30:
            lines.append(cur)
            cur = []
        cur.append(i)
    lines.append(cur)
    for k, ln in enumerate(lines):
        spans = "".join(f'<tspan class="wd{i}">{escape(words[i])} </tspan>' for i in ln)
        o.append(f'<text x="60" y="{132 + k * 28}" font-family="{SANS}" font-size="18" font-weight="500" fill="{t["ink"]}">{spans}</text>')
    # risposta
    o.append(f'<g class="rep"><rect x="40" y="250" width="372" height="224" rx="14" fill="{t["chip"]}"/>')
    o.append(text(60, 278, "CLAUDE  ·  NARWHAL", 11, t["faint"], MONO, 600, ls=2))
    rep = [f"Pronta la tavola di {m['codice']} (BOZZA):", "paratia stagna ord. 4, 6 mm, 5083, 41,6 kg.",
           f"Fori: {holes.split(', 1×')[0]}, porta 560×1100,", "due scoli Ø40 al bordo.", "",
           "PDF in Download › Narwhal", "e scaricabile qui:"]
    for k, line in enumerate(rep):
        o.append(text(60, 306 + k * 22, line, 15, t["ink"]))
    o.append(text(60, 306 + 7 * 22, "http://127.0.0.1:…/NW80-PA-002_revA.pdf", 13, t["acc"], MONO, 600))
    o.append("</g>")
    # tool
    for i, (name, a, b) in enumerate(steps):
        y0 = 72 + i * 102
        o.append(f'<g class="s{i}"><rect x="452" y="{y0}" width="404" height="84" rx="12" fill="{t["card"]}" stroke="{t["cardb"]}"/>')
        o.append(f'<circle cx="480" cy="{y0 + 30}" r="8" fill="{t["acc"]}"/>')
        o.append(text(498, y0 + 35, name, 16, t["ink"], MONO, 700))
        o.append(text(480 - 8, y0 + 60, a, 14, t["ink"], SANS, 500))
        o.append(text(472, y0 + 76, b if len(b) <= 52 else b[:51] + "…", 12, t["sub"], MONO, 400))
        o.append("</g>")
        o.append(f'<path class="c{i}" pathLength="1" d="M826 {y0 + 26} l7 7 l13 -14" fill="none" stroke="{t["acc"]}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
        if i < 3:
            o.append(f'<line class="d{i}" x1="480" y1="{y0 + 84}" x2="480" y2="{y0 + 102}" stroke="{t["acc"]}" stroke-width="2"/>')
    # risultato: mini tavola reale
    sc = data["scene"]
    S = 360 / sc.width
    ox, oy = 898, 76
    g = [f'<g class="res"><rect x="{ox - 8}" y="{oy - 8}" width="{sc.width * S + 16}" height="{sc.height * S + 16}" rx="6" fill="{t["paper"]}" stroke="{t["cardb"]}"/>']
    from narwhal_mcp.drawing.scene import Line

    for it in sc.items:
        if isinstance(it, Line) and it.layer in ("cornice", "cartiglio", "visible", "quote", "section"):
            col = t["squote"] if it.layer == "quote" else t["sline"]
            pts = [(ox + x * S, oy + (sc.height - y) * S) for x, y in it.points]
            g.append(f'<path d="{d_of(pts, it.closed)}" fill="none" stroke="{col}" stroke-width="{0.5 if it.layer != "visible" else 0.9}"/>')
    g.append("</g>")
    o += g
    fy = oy + sc.height * S + 26
    o.append(f'<g class="res"><rect x="890" y="{fy}" width="376" height="58" rx="10" fill="{t["card"]}" stroke="{t["cardb"]}"/>')
    o.append(f'<rect x="906" y="{fy + 12}" width="28" height="34" rx="3" fill="{t["acc"]}"/>')
    o.append(text(920, fy + 34, "PDF", 10, "#FFFFFF", MONO, 700, "middle"))
    o.append(text(946, fy + 26, "NW80-PA-002_revA.pdf", 15, t["ink"], MONO, 700))
    o.append(text(946, fy + 45, "Download › Narwhal  ·  link locale  ·  allegato", 12, t["sub"], MONO, 400))
    o.append("</g>")
    ye = 72 + 3 * 102 + 42
    o.append(f'<path class="rl" pathLength="1" d="M856 {ye} C 872 {ye}, 872 {fy + 29}, 888 {fy + 29}" fill="none" stroke="{t["acc"]}" stroke-width="1.5" stroke-dasharray="1"/>')
    o.append("</svg>")
    return "".join(o)


# --- 3. sheet: la tavola reale che si compone ----------------------------------------------------------------------------
def sheet(data, t):
    from narwhal_mcp.drawing.scene import Line, Text

    sc = data["scene"]
    W = 1280
    S = W / sc.width
    H = round(sc.height * S)
    T = 14
    style = (
        f".fr{{opacity:0;animation:fr {T}s ease-out infinite}}@keyframes fr{{0%,2%{{opacity:0}}8%,94%{{opacity:1}}100%{{opacity:0}}}}"
        f".vl{{stroke-dasharray:1;stroke-dashoffset:1;animation:vl {T}s ease-in-out infinite}}@keyframes vl{{0%,8%{{stroke-dashoffset:1}}32%,94%{{stroke-dashoffset:0;opacity:1}}100%{{opacity:0}}}}"
        f".qt{{opacity:0;animation:qt {T}s ease-out infinite}}@keyframes qt{{0%,33%{{opacity:0}}40%,94%{{opacity:1}}100%{{opacity:0}}}}"
        f".tb{{opacity:0;animation:tb {T}s ease-out infinite}}@keyframes tb{{0%,10%{{opacity:0}}16%,94%{{opacity:1}}100%{{opacity:0}}}}"
        f".nt{{opacity:0;animation:nt {T}s ease-out infinite}}@keyframes nt{{0%,42%{{opacity:0}}50%,94%{{opacity:1}}100%{{opacity:0}}}}"
        f".ho{{opacity:0;animation:ho {T}s ease-out infinite}}@keyframes ho{{0%,52%{{opacity:0}}62%,94%{{opacity:1}}100%{{opacity:0}}}}"
        f".bz{{opacity:0;animation:bz {T}s ease-out infinite;transform-box:fill-box;transform-origin:center}}"
        "@keyframes bz{0%,66%{opacity:0;transform:scale(1.4) rotate(-8deg)}70%,94%{opacity:1;transform:scale(1) rotate(-8deg)}100%{opacity:0}}"
    )
    o = [svg_open(W, H, "La tavola reale della paratia stagna NW80-PA-002 composta dal server: vista, quote, tabella fori, note, distinta", style)]
    o.append(f'<rect width="{W}" height="{H}" fill="{t["paper"]}"/>')
    strip_x = (sc.width - 10 - 120) * S          # striscia laterale del template A3
    colors = {"cornice": t["sline"], "cartiglio": t["sline"], "visible": t["sline"], "section": t["sline"], "hidden": t["faint"],
              "quote": t["squote"], "retino": t["faint"], "testo": t["sline"], "bozza": t["sbozza"], "evidenza": t["acc"]}
    for it in sc.items:
        col = colors.get(it.layer, t["sline"])
        if isinstance(it, Line):
            pts = [(x * S, (sc.height - y) * S) for x, y in it.points]
            if it.layer == "visible":
                o.append(f'<path class="vl" pathLength="1" d="{d_of(pts, it.closed)}" fill="none" stroke="{col}" stroke-width="1.8" stroke-linejoin="round"/>')
            else:
                cls = "qt" if it.layer == "quote" else ("ho" if pts and pts[0][0] > strip_x and pts[0][1] > 0.25 * H else "fr")
                w = {"cornice": 2.2, "cartiglio": 1.0}.get(it.layer, 1.0)
                o.append(f'<path class="{cls}" d="{d_of(pts, it.closed)}" fill="none" stroke="{col}" stroke-width="{w}"/>')
        elif isinstance(it, Text):
            x, y = it.x * S, (sc.height - it.y) * S
            in_strip = x > strip_x
            if it.layer == "bozza":
                cls = "bz" if "BOZZA" == it.text.strip() else "tb"
            elif it.layer == "quote":
                cls = "qt"
            elif in_strip and y > 0.72 * H:
                cls = "tb"
            elif in_strip and ("FORI" in it.text or (y > 0.21 * H and y < 0.72 * H and not it.text.startswith(("NOTE", "NW80", "Paratia", "Porta", "continuo", "primer", "Quote", "Spigoli")))):
                cls = "ho"
            elif in_strip:
                cls = "nt"
            else:
                cls = "tb"
            anchor = "middle" if it.anchor == "center" else "start"
            rot = f' transform="rotate({-it.rotation:g} {x:.1f} {y:.1f})"' if it.rotation else ""
            o.append(f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}" font-family="{SANS}" font-size="{it.height * 1.35 * S:.1f}" '
                     f'fill="{col}" text-anchor="{anchor}"{rot}>{escape(it.text)}</text>')
    o.append("</svg>")
    return "".join(o)


if __name__ == "__main__":
    data = real_data()
    for name, fn in (("hero", hero), ("flow", flow), ("sheet", sheet)):
        for theme, t in THEMES.items():
            p = OUT / f"{name}-{theme}.svg"
            p.write_text(fn(data, t), encoding="utf-8")
            print(f"{p.relative_to(ROOT)}  {p.stat().st_size / 1024:.0f} KB", file=sys.stderr)
