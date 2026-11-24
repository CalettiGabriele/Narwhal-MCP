import pytest

from narwhal_mcp.domain.drawing import DrawingGeometry, DrawingItem
from narwhal_mcp.domain.models import Fidelity, GeometryKind, ModelObject
from narwhal_mcp.services.project import Project, ProjectError, inside


def test_open_creates_structure_and_manifest(tmp_path):
    p = Project.open(tmp_path / "x", name="demo")
    for d in ("sources", "derived", "drawings", "sheets", "exports", "reports", "revisions"):
        assert (p.root / d).is_dir()
    assert Project.open(tmp_path / "x").manifest.name == "demo"


def test_inside_blocks_escape(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    assert inside(root, root / "exports" / "a.pdf")
    with pytest.raises(ProjectError, match="fuori"):
        inside(root, root / ".." / "altro.txt")
    with pytest.raises(ProjectError, match="fuori"):
        inside(root, tmp_path / "estraneo.txt")


def test_revisions_ids_and_selection(project):
    r1 = project.record_revision("GC", "uno", {"a": 1})
    r2 = project.record_revision("GC", "due", {})
    assert (r1.number, r2.number, project.manifest.current_revision) == (1, 2, 2)
    assert [r.note for r in project.revisions()] == ["uno", "due"]
    assert project.new_id("S", "quota 5") == "S1-quota-5" and project.new_id("S") == "S2"
    with pytest.raises(ProjectError, match="non confermata"):
        project.require_selection("sel-x")


def test_objects_roundtrip_and_missing(project):
    o = ModelObject(id="a-1", kind=GeometryKind.BREP, fidelity=Fidelity.EXACT, bbox=[0, 0, 0, 1, 1, 1])
    project.save_objects({o.id: o})
    assert project.get_objects(["a-1"])[0].bbox == [0, 0, 0, 1, 1, 1]
    with pytest.raises(ProjectError, match="non trovati"):
        project.get_objects(["zz"])


def test_cleanup_removes_only_generated_artifacts(project):
    o = ModelObject(id="a-1", kind=GeometryKind.BREP, fidelity=Fidelity.EXACT, bbox=[0, 0, 0, 1, 1, 1])
    project.save_objects({o.id: o})
    project.save_drawing(DrawingItem(id="V1", kind="view", label="top", selection_id="s", object_ids=["a-1"],
                                     geometry=DrawingGeometry(kind="view", look=[0, 0, -1], up=[0, 1, 0], fidelity=Fidelity.EXACT)))
    (project.root / "exports" / "pacchetto").mkdir()
    (project.root / "exports" / "pacchetto" / "x.pdf").write_bytes(b"x")
    res = project.cleanup("sessione")
    assert res["removed_files"] == 2 and not list((project.root / "exports").iterdir())
    assert "a-1" in project.objects() and project.manifest.name   # oggetti e manifest restano
    with pytest.raises(ProjectError):
        project.cleanup("tavola")
    with pytest.raises(ProjectError, match="Ambito"):
        project.cleanup("tutto")
