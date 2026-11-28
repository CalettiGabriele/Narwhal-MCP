"""Worker: esegue UNA operazione geometrica in un processo separato.

Uso: python -m narwhal_mcp.engines.native.worker <operazione> <input.json> <output.json>

Motivi: (1) OpenCASCADE scrive sullo stdout e corromperebbe il canale stdio del server MCP; (2) i file di input possono
essere non fidati o pesanti: un timeout e un limite di memoria (dove il sistema lo permette) proteggono il server.
"""

import json
import os
import sys
import traceback
from pathlib import Path


def _isolate() -> None:
    os.dup2(2, 1)  # stdout -> stderr: nulla di OCC arriva al canale del server
    limit_mb = int(os.environ.get("NARWHAL_WORKER_MEM_MB", "4096"))
    if sys.platform.startswith("linux") and limit_mb > 0:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (limit_mb * 2**20, limit_mb * 2**20))


def main(argv: list[str]) -> int:
    _isolate()
    op, inp, outp = argv[1], Path(argv[2]), Path(argv[3])
    try:
        args = json.loads(inp.read_text(encoding="utf-8"))
        from . import ops_geom, ops_read, ops_tube

        root = Path(args["root"]) if "root" in args else None
        if op == "read":
            fn = {"step": ops_read.read_step, "3dm": ops_read.read_3dm, "mesh": ops_read.read_mesh, "dxf": ops_read.read_dxf,
                  "iges": ops_read.read_iges, "svg": ops_read.read_svg}[args["format"]]
            result = fn(Path(args["path"]), Path(args["derived_dir"]), args.get("units"))
        elif op == "describe":
            result = ops_geom.describe(root, args["objects"])
        elif op == "section":
            result = ops_geom.section(root, args["objects"], args["origin"], args["normal"], args["look"], args["up"])
        elif op == "view":
            result = ops_geom.view(root, args["objects"], args["look"], args["up"], args["hidden_lines"])
        elif op == "plate_info":
            result = ops_geom.plate_info(root, args["objects"])
        elif op == "build_part":
            from . import ops_build

            result = ops_build.build_part(args["spec"], Path(args["path"]))
        elif op == "sketch":
            from ...drawing.sketch import vectorize

            result = vectorize(args["path"], args.get("simplify_px"))
        elif op == "contacts":
            from . import ops_assembly

            result = ops_assembly.contacts(root, args["objects"], args["tol"])
        elif op == "plate_sections":
            result = ops_geom.plate_sections(root, args["objects"])
        elif op == "plate_views":
            result = ops_geom.plate_views(root, args["objects"])
        elif op == "face_signature":
            result = ops_geom.face_signature(root, args["objects"])
        elif op == "stations":
            result = ops_geom.stations(root, args["objects"], args["axis"], args["positions"])
        elif op == "mesh3d":
            result = ops_geom.mesh3d(root, args["objects"], args["deflection"])
        elif op == "tube_primitives":
            result = ops_tube.primitives(root, args["objects"])
        elif op == "edges3d":
            result = ops_geom.edges3d(root, args["objects"], args["deflection"])
        elif op == "export_model":
            result = ops_geom.export_model(root, args["objects"], args["format"], Path(args["path"]))
        elif op == "ping":
            import OCP  # noqa: F401
            import rhino3dm
            import trimesh

            result = {"rhino3dm": rhino3dm.__version__, "trimesh": trimesh.__version__}
        else:
            raise ValueError(f"Operazione sconosciuta: {op}")
        outp.write_text(json.dumps({"ok": True, "result": result}), encoding="utf-8")
        return 0
    except BaseException as exc:  # noqa: BLE001
        outp.write_text(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()}), encoding="utf-8")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
