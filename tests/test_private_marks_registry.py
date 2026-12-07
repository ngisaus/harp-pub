import os

from harp.sources import private_marks


def _w(path, text):
    with open(path, "w") as fh:
        fh.write(text)
    return path


def test_extracts_filed_once_and_never_replaced(tmp_path):
    drop = tmp_path / "drop"
    drop.mkdir()
    reg = str(tmp_path / "registry")
    a = _w(str(drop / "marks.xlsx"), "august")
    assert len(private_marks.file_into_registry([a], reg, "2026-08")) == 1
    # Same content again (September was August's file): not copied.
    b = _w(str(tmp_path / "sept.xlsx"), "august")
    assert private_marks.file_into_registry([b], reg, "2026-09") == []
    # Different content, same name: kept beside, original untouched.
    c = _w(str(drop / "marks.xlsx"), "november")
    out = private_marks.file_into_registry([c], reg, "2026-11")
    assert [os.path.basename(p) for p in out] == ["2026-11_marks.xlsx"]
    assert open(os.path.join(reg, "marks.xlsx")).read() == "august"
    assert private_marks.registry_has_extracts(reg)


def test_registry_dir_from_config():
    class C:
        sources = {"private_marks": {"extracts_dir": "./x"}}
    assert private_marks.registry_dir(C()) == "./x"
    C.sources = {}
    assert private_marks.registry_dir(C()) == private_marks.REGISTRY_DIR


def test_sweep_finds_extracts_anywhere_in_the_intake(tmp_path, monkeypatch):
    from harp import package
    intake = tmp_path / "intake"
    (intake / "2026-10" / "2026-10-002").mkdir(parents=True)
    _w(str(intake / "2026-10" / "2026-10-002" / "late marks.xlsx"), "m")
    _w(str(intake / "2026-10" / "SOURCE.xlsx"), "s")
    calls = []

    class Item:
        def __init__(self, kind):
            self.kind = kind

    def classify(path):
        calls.append(path)
        return Item("private_marks" if "marks" in path else "job_list")
    monkeypatch.setattr(package, "classify", classify)
    reg = str(tmp_path / "registry")
    out = private_marks.sweep_intake(str(intake), reg)
    assert [os.path.basename(p) for p in out] == ["late marks.xlsx"]
    assert len(calls) == 2
    assert private_marks.sweep_intake(str(intake), reg) == []
    assert len(calls) == 2              # each workbook looked at once
