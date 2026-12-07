"""Two names used before they existed, in branches nothing covered.

Both were one-line omissions in `harp/cli.py` that only fired on a path no
test and no normal run took. The first killed `harp lot` outright - not
degraded, not partial: a traceback after the walkback CSV was written, so the
walk looked like it had worked and no geometry came out. It was found by
running the command plainly in order to check something else.

These tests assert the names are bound at the point they are used, which is
cheaper than reaching the branches and catches the same class of fault.
"""

import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

SOURCE = os.path.join(ROOT, "harp", "cli.py")


def _function(name: str):
    with open(SOURCE, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError("{} is not in cli.py".format(name))


def _bound(fn) -> set:
    """Every name the function binds: assignments, imports, for targets."""
    out = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            out.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                out.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.arg):
            out.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            # `except X as exc` binds a plain string, not a Name node.
            out.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            out.add(node.name)
    return out


def test_cmd_lot_binds_everything_it_passes_to_pull_geometry():
    """`advices` was assigned only inside the --provenance branch and passed
    unconditionally, so `harp lot` without --provenance raised
    UnboundLocalError."""
    fn = _function("cmd_lot")
    bound = _bound(fn)
    for name in ("profile", "sheets", "advices"):
        assert name in bound, name


def test_cmd_areas_binds_mills():
    """`mills` was imported in cmd_mills and used in cmd_areas, so
    `harp areas --missing --register ...` raised NameError on the line meant
    to build the worksheet."""
    assert "mills" in _bound(_function("cmd_areas"))


def test_every_command_binds_the_names_it_reads():
    """The general case, so the next one of these is caught by a test rather
    than by somebody running the command.

    Checked per command function against the module's own globals, so a name
    that is neither a global, a builtin nor bound locally is a fault.
    """
    import builtins
    with open(SOURCE, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    top = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            top.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                top.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    top.add(t.id)
    known = top | set(dir(builtins))
    bad = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        if not node.name.startswith("cmd_"):
            continue
        bound = _bound(node)
        # Comprehension and lambda targets bind in their own scope; gather
        # them rather than reporting them as unbound.
        for inner in ast.walk(node):
            if isinstance(inner, (ast.ListComp, ast.SetComp, ast.DictComp,
                                  ast.GeneratorExp)):
                for gen in inner.generators:
                    for n in ast.walk(gen.target):
                        if isinstance(n, ast.Name):
                            bound.add(n.id)
        for inner in ast.walk(node):
            if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Load):
                if inner.id not in bound and inner.id not in known:
                    bad.append("{}: {}".format(node.name, inner.id))
    assert not bad, "names read but never bound: {}".format(sorted(set(bad)))


def test_intake_drops_reads_month_folder_and_submissions(tmp_path):
    """October 2026's files sit in the month folder itself; earlier months
    in submission folders. Both must be searched for advices and lot
    details, or October's lot packages lose their shipment advices."""
    from harp.cli import _intake_drops
    (tmp_path / "2026-05" / "2026-05-001").mkdir(parents=True)
    (tmp_path / "2026-10").mkdir()
    (tmp_path / "2026-10" / "HAN-268 = HP075361.pdf").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("not a month")
    drops = [os.path.relpath(d, tmp_path) for d in _intake_drops(str(tmp_path))]
    assert drops == ["2026-05", os.path.join("2026-05", "2026-05-001"), "2026-10"]


def test_intake_drops_missing_root():
    from harp.cli import _intake_drops
    assert _intake_drops("/no/such/intake") == []


def test_months_up_to_legacy_until_run_on_the_legacy_service(monkeypatch):
    from harp import cli
    got = {}
    monkeypatch.setattr(cli, "cmd_run",
                        lambda cfg, args: got.update(
                            det=dict(cfg.sources.get("detection") or {})) or 0)
    cli.main(["--config", "harmac-dev", "run", "x", "--month", "2026-10"])
    assert got["det"]["service"] == "legacy"
    cli.main(["--config", "harmac-dev", "run", "x", "--month", "2026-11",
              "--detection-run", "fw-1"])
    assert got["det"].get("service") != "legacy"
    assert got["det"]["run_id"] == "fw-1"
    cli.main(["--config", "harmac-dev", "run", "x", "--month", "2026-10",
              "--service", "fellwatch"])
    assert got["det"]["service"] == "fellwatch"
