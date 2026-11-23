"""Tema Narwhal per le MCP App.

Principio: l'interfaccia "veste" i colori, i font e il tema chiaro/scuro dell'host (Claude Desktop, Codex, ...), che il
renderer espone come variabili standard MCP Apps (`--color-background-primary`, `--color-text-primary`, `--font-sans`...).
L'identità Narwhal sta in pochi elementi costanti: il marchio, un solo colore d'accento (arancione segnale, lo stesso che
evidenzia la selezione nei disegni), le etichette in maiuscoletto monospaziato e il "foglio" tecnico con griglia leggera.
I valori dopo la virgola sono i ripieghi per host che non passano variabili.
"""

from prefab_ui.themes.base import Theme

# Token del marchio (anche per il README e per eventuali materiali futuri)
INK = "#0F2233"          # inchiostro: testo e linee in chiaro
SIGNAL = "#E8590C"       # arancione segnale: accento unico
SIGNAL_DARK = "#FF7A33"  # stesso accento, più luminoso sul fondo scuro
PAPER = "#FBFAF7"        # carta del foglio tecnico

_HOST_LIGHT = f"""
--background: var(--color-background-primary, #ffffff);
--foreground: var(--color-text-primary, {INK});
--card: var(--color-background-primary, #ffffff);
--card-foreground: var(--color-text-primary, {INK});
--popover: var(--color-background-primary, #ffffff);
--popover-foreground: var(--color-text-primary, {INK});
--secondary: var(--color-background-secondary, #f3f3f1);
--secondary-foreground: var(--color-text-primary, {INK});
--muted: var(--color-background-secondary, #f3f3f1);
--muted-foreground: var(--color-text-secondary, #5b6672);
--accent: var(--color-background-tertiary, #ecebe7);
--accent-foreground: var(--color-text-primary, {INK});
--border: var(--color-border-primary, #e3e2de);
--input: var(--color-border-primary, #dcdbd6);
--destructive: var(--color-text-danger, #c0392b);
--primary: var(--color-text-primary, {INK});
--primary-foreground: var(--color-background-primary, #ffffff);
--ring: {SIGNAL};
--radius: var(--border-radius-md, 0.5rem);
--card-padding-y: 0.75rem;
--layout-gap: 0.75rem;
--nw-signal: {SIGNAL};
--nw-signal-soft: color-mix(in srgb, {SIGNAL} 12%, transparent);
--nw-paper: {PAPER};
--nw-grid: rgba(15, 34, 51, 0.06);
--nw-ink: {INK};
--nw-ink-2: #7d8794;
--nw-dim: #a8b0b8;
--nw-quote: #1f5fa8;
--nw-hatch: #8a939c;
--nw-draft: #c0392b;
"""

_HOST_DARK = f"""
--background: var(--color-background-primary, #1f1f1e);
--foreground: var(--color-text-primary, #ecebe8);
--card: var(--color-background-primary, #1f1f1e);
--card-foreground: var(--color-text-primary, #ecebe8);
--popover: var(--color-background-secondary, #2a2a28);
--popover-foreground: var(--color-text-primary, #ecebe8);
--secondary: var(--color-background-secondary, #2a2a28);
--secondary-foreground: var(--color-text-primary, #ecebe8);
--muted: var(--color-background-secondary, #2a2a28);
--muted-foreground: var(--color-text-secondary, #a3a29d);
--accent: var(--color-background-tertiary, #33322f);
--accent-foreground: var(--color-text-primary, #ecebe8);
--border: var(--color-border-primary, #3a3936);
--input: var(--color-border-primary, #44433f);
--destructive: var(--color-text-danger, #ff6b5b);
--primary: var(--color-text-primary, #ecebe8);
--primary-foreground: var(--color-background-primary, #1f1f1e);
--ring: {SIGNAL_DARK};
--nw-signal: {SIGNAL_DARK};
--nw-signal-soft: color-mix(in srgb, {SIGNAL_DARK} 16%, transparent);
--nw-paper: #171a1d;
--nw-grid: rgba(255, 255, 255, 0.05);
--nw-ink: #dfe5ea;
--nw-ink-2: #8f99a3;
--nw-dim: #5c6670;
--nw-quote: #7fb2ff;
--nw-hatch: #6f7880;
--nw-draft: #ff7b6b;
"""

_CSS = """
.pf-app-root { font-family: var(--font-sans, ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif); }

/* barra del marchio */
.nw-bar { display: flex; align-items: center; gap: .6rem; min-height: 2rem; }
.nw-brand { display: flex; align-items: center; gap: .45rem; color: var(--foreground); }
.nw-brand svg { display: block; }
.nw-title { font-weight: 600; font-size: .95rem; letter-spacing: -.01em; }
.nw-accent { color: var(--nw-signal); margin-left: -.2rem; }
.nw-sub { color: var(--muted-foreground); font-size: .8rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.nw-spacer { flex: 1; }

/* etichette tecniche: maiuscoletto monospaziato */
.nw-label { font-family: var(--font-mono, ui-monospace, "SF Mono", Menlo, Consolas, monospace); font-size: .68rem;
  letter-spacing: .08em; text-transform: uppercase; color: var(--muted-foreground); }
.nw-mono { font-family: var(--font-mono, ui-monospace, "SF Mono", Menlo, Consolas, monospace); font-size: .78rem; }
.nw-hint { color: var(--muted-foreground); font-size: .78rem; }

/* timbro di stato (non usato in Studio) */
.nw-draft { font-family: var(--font-mono, ui-monospace, monospace); font-size: .62rem; letter-spacing: .14em; font-weight: 600;
  color: var(--nw-draft); border: 1px solid currentColor; border-radius: 3px; padding: 1px 5px; }

/* foglio tecnico: carta con griglia leggera, bordo sottile */
.nw-sheet { background-color: var(--nw-paper);
  background-image: linear-gradient(var(--nw-grid) 1px, transparent 1px), linear-gradient(90deg, var(--nw-grid) 1px, transparent 1px);
  background-size: 16px 16px; border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.nw-plain { background-image: none; }
.nw-sheet svg { display: block; width: 100%; height: auto; }
.nw-sheet-empty { padding: 2.5rem 1rem; text-align: center; }

/* linee dei disegni: i colori seguono il tema (le anteprime SVG usano queste classi) */
.nw-l { fill: none; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.nw-l-evidenza { stroke-width: 2px; }
.nw-l-visible, .nw-l-section, .nw-l-cornice, .nw-l-cartiglio, .nw-l-testo { stroke: var(--nw-ink); }
.nw-l-evidenza { stroke: var(--nw-signal); stroke-width: 2px; }
.nw-l-sfondo { stroke: var(--nw-dim); }
.nw-l-hidden { stroke: var(--nw-ink-2); }
.nw-l-retino { stroke: var(--nw-hatch); }
.nw-l-quote { stroke: var(--nw-quote); }
.nw-l-bozza { stroke: var(--nw-draft); }
.nw-t { stroke: none; fill: var(--nw-ink); }
.nw-t-quote { fill: var(--nw-quote); }
.nw-t-bozza { fill: var(--nw-draft); }
.nw-t-evidenza { fill: var(--nw-signal); }

/* segmenti (viste, modello/tavola) */
.nw-seg { display: inline-flex; gap: 2px; padding: 2px; border-radius: calc(var(--radius) + 2px); background: var(--muted); }
.nw-seg button { height: 1.75rem; }
.nw-seg .nw-seg-on { background: var(--background); box-shadow: 0 1px 2px rgba(0,0,0,.12); font-weight: 600; }

/* passi numerati */
.nw-step { display: flex; align-items: center; gap: .5rem; }
.nw-step-n { font-family: var(--font-mono, ui-monospace, monospace); font-size: .7rem; width: 1.25rem; height: 1.25rem;
  border-radius: 999px; display: inline-flex; align-items: center; justify-content: center;
  border: 1px solid var(--border); color: var(--muted-foreground); }
.nw-step-on .nw-step-n { border-color: var(--nw-signal); color: var(--nw-signal); background: var(--nw-signal-soft); }

/* azione principale: l'unico punto arancione dell'interfaccia */
.nw-primary { background: var(--nw-signal) !important; color: #fff !important; border-color: transparent !important; }
.nw-primary:hover { filter: brightness(1.05); }

.nw-foot { border-top: 1px solid var(--border); padding-top: .5rem; }
.nw-viewer { border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.nw-viewer iframe { display: block; border: 0; width: 100%; }
.nw-tree { border: 1px solid var(--border); border-radius: var(--radius); padding: .25rem .5rem .5rem; }
.nw-tree-head { display: flex; align-items: center; gap: .5rem; padding: .35rem 0 .45rem; border-bottom: 1px solid var(--border);
  margin-bottom: .25rem; flex-wrap: wrap; }
.nw-tree-title { font-weight: 600; font-size: .85rem; }
.nw-tree-row { display: flex; align-items: center; gap: .45rem; min-height: 1.9rem; border-radius: 6px; padding: 0 .25rem; }
.nw-tree-row:hover { background: var(--muted); }
.nw-check { color: var(--muted-foreground); }
.nw-check-on { color: var(--nw-signal) !important; }
.nw-tree-leaf { padding-left: 2.6rem; }
.nw-tree-label { font-size: .85rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.nw-search { display: flex; align-items: center; gap: .25rem; flex: 1 1 14rem; min-width: 0; max-width: 22rem; }
.nw-search-input { height: 1.9rem; font-size: .82rem; }
.nw-formats { display: grid; grid-template-columns: 1fr 1fr; gap: .4rem .75rem; padding: .25rem 0; }
.nw-drop { border-radius: var(--radius); min-height: 200px; display: flex; align-items: center; justify-content: center; }
"""

NARWHAL_THEME = Theme(light_css=_HOST_LIGHT, dark_css=_HOST_DARK, css=_CSS, gradient=False)
