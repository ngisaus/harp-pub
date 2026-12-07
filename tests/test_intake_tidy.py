import importlib.util
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "intake_tidy", os.path.join(HERE, "tools", "intake_tidy.py"))
tidy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tidy)


def _w(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write("x")


def test_loose_months_move_and_mixed_months_are_left(tmp_path):
    root = str(tmp_path)
    _w(os.path.join(root, "2026-10", "SOURCE.xlsx"))
    _w(os.path.join(root, "2026-09", "late.pdf"))
    _w(os.path.join(root, "2026-09", "2026-09-001", "lots.xlsx"))
    _w(os.path.join(root, "2026-11", "2026-11-001", "lots.xlsx"))
    steps = {m: a for m, a, _f in tidy.plan(root)}
    assert steps == {"2026-09": "leave", "2026-10": "move", "2026-11": "tidy"}
    assert tidy.main(["--intake", root]) == 0         # a plan changes nothing
    assert os.path.isfile(os.path.join(root, "2026-10", "SOURCE.xlsx"))
    tidy.main(["--intake", root, "--go"])
    assert os.path.isfile(os.path.join(root, "2026-10", "2026-10-001",
                                       "SOURCE.xlsx"))
    assert os.path.isfile(os.path.join(root, "2026-09", "late.pdf"))
