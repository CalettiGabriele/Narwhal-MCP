"""Anteprime ombreggiate con geometria reale: le mesh devono racchiudere il volume del solido, con normali verso l'esterno."""
import numpy as np
import pytest

from narwhal_mcp.drawing import shade
from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native


@pytest.fixture
def nw(tmp_path, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    return n


def _signed_volume(P, I):
    t = P[I]
    return float(np.sum(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2]))) / 6)


def test_mesh_volume_and_normals_match_the_solid(nw):
    nw.build_from_spec({"name": "Piastra", "materiale": "AH36", "shape": {"shape": "plate", "length": 200, "width": 100, "thickness": 10,
                        "corner_radius": 10, "holes": [{"kind": "circle", "d": 30, "center": [100, 50]}]}})
    nw.build_from_spec({"name": "Tubo", "materiale": "316L", "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2, "bend_radius": 50,
                        "path": [[0, 0, 0], [600, 0, 0], [600, 400, 0]]}})
    objs = list(nw.project.objects().values())
    meshes, _ = nw._object_meshes(objs)
    for o, d in zip(objs, nw.engine.describe(objs, nw.project.derived)):
        P, N, I = shade.decode_mesh(meshes[o.id])
        assert _signed_volume(P, I) == pytest.approx(d["volume_mm3"], rel=0.01)           # chiusa e con orientamento verso l'esterno
        t = P[I]
        geo = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        assert np.all(np.einsum("ij,ij->i", geo, N[I].mean(axis=1)) > 0)                  # normali concordi con i triangoli


def test_stl_gets_smooth_normals_only_where_the_surface_is_smooth(nw, samples):
    nw.import_model(str(samples / "staffa.stl"))
    (o,) = nw.project.objects().values()
    P, N, I = shade.decode_mesh(nw._object_meshes([o])[0][o.id])
    tri_n = np.cross(P[I][:, 1] - P[I][:, 0], P[I][:, 2] - P[I][:, 0])
    tri_n /= np.linalg.norm(tri_n, axis=1)[:, None]
    assert np.all(np.einsum("ij,ij->i", tri_n, N[I].mean(axis=1)) > 0.5)                       # staffa a spigoli vivi: normali ≈ facce


def test_shaded_png_of_a_built_part(nw):
    from PIL import Image
    import io

    nw.build_from_spec({"name": "Flangia", "shape": {"shape": "revolve", "profile": [[20, 0], [60, 0], [60, 10], [30, 10], [30, 40], [20, 40]]}})
    ids = [o["id"] for o in nw.find_objects()["objects"]]
    img = Image.open(io.BytesIO(nw.render_shaded_png(ids, "iso"))).convert("RGB")
    arr = np.asarray(img).astype(int)
    covered = (np.abs(arr - np.array(shade.BACKGROUND)).sum(axis=2) > 30).mean()
    assert 0.05 < covered < 0.6 and len(np.unique(arr.reshape(-1, 3), axis=0)) > 30                 # sagoma piena, con sfumature (Gouraud)


def test_viewer_gets_meshes_for_every_3d_object(nw, samples):
    nw.import_model(str(samples / "assieme_paratia.step"))
    meshes, unshaded = nw.model_meshes()
    assert unshaded == 0 and len(meshes) == len(nw.project.objects()) and all(m["tris"] > 0 for m in meshes)
