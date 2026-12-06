"""Registra docs/readme/studio.gif: Narwhal Studio reale (modello del veliero che ruota, poi la tavola della paratia).

    uv run python docs/readme/make_studio_gif.py

Serve Google Chrome (modalità headless, rende l'app Prefab come in Claude Desktop) e ffmpeg. Percorso di Chrome
modificabile con CHROME=/percorso/del/binario.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
FRAMES, DEFAULT_CAM = 36, "{ az: -45, el: 30, zoom: 1, px: 0, py: 0, view: 'iso' }"
LIGHT = "<head><script>document.documentElement.style.colorScheme='light'</script><style>html,body{background:#fff}</style>"


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="narwhal-gif-"))
    os.environ["NARWHAL_HOME"] = str(work / "home")
    os.environ["NARWHAL_DOWNLOADS"] = str(work / "dl")
    from narwhal_mcp.server import views
    from narwhal_mcp.server.ui.viewer import model_viewer_html, sheet_viewer_html
    from narwhal_mcp.services.narwhal import Narwhal

    n = Narwhal()
    n.open_project(None, None, None)
    src = n.import_model(str(ROOT / "samples" / "veliero_8m_nw80.3dm"))["source_id"]
    n.set_sheet_defaults("G. Caletti", "NW80 / 2026")
    objs, key = n.model_edges([src])
    (part,) = n.find_objects(name="stagna sala")["objects"]
    tree = n.selection_tree([part["id"]], [], [src])["tree"]
    base = {"has_model": True, "tree": tree, "sources": [src], "n_sel": 1, "objects_total": len(objs),
            "info": f"{len(objs)} oggetti · 1 selezionati · fedeltà exact"}
    pages = []
    for k in range(FRAMES):
        cam = "{ az: %.1f, el: 24, zoom: 1.08, px: 0, py: 0, view: '' }" % (-45 + 360 * k / FRAMES)
        app = views.studio_app({})
        app.state.update(base, viewer=model_viewer_html(objs, [part["id"]], key).replace(DEFAULT_CAM, cam))
        pages.append(("f%02d" % k, app))
    res = n.quick_sheet(codice="NW80-PA-002")
    app = views.studio_app({})
    app.state.update(base, viewer=model_viewer_html(objs, [part["id"]], key), canvas="sheet", sheet_id=res["sheet_id"],
                     sheet_viewer=sheet_viewer_html(n.render_sheet_svg(res["sheet_id"])["svg"], res["sheet_id"]),
                     sheet_info=f"Scala {res['scale']} su A3 · {res['holes']}")
    pages.append(("sheet", app))
    for name, app in pages:
        (work / f"{name}.html").write_text(app.html().replace("<head>", LIGHT, 1), encoding="utf-8")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=900,1020",
                        "--virtual-time-budget=9000", f"--screenshot={work / name}.png", (work / f"{name}.html").as_uri()],
                       check=True, capture_output=True)
    lst = "".join(f"file '{work / ('f%02d' % k)}.png'\nduration 0.09\n" for k in range(FRAMES))
    lst += f"file '{work / 'sheet.png'}'\nduration 3.2\nfile '{work / 'sheet.png'}'\n"
    (work / "list.txt").write_text(lst, encoding="utf-8")
    out = Path(__file__).parent / "studio.gif"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"), "-vf",
                    "crop=800:590:50:60,fps=14,scale=760:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", "-loop", "0", str(out)], check=True)
    shutil.rmtree(work, ignore_errors=True)
    print(f"{out.relative_to(ROOT)}  {out.stat().st_size / 1024:.0f} KB", file=sys.stderr)


if __name__ == "__main__":
    main()
