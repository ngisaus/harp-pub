"""The Cloud Run state wrapper - lock, pull, run, push - against a fake bucket."""

import os
import shutil

import pytest

from harp import cloudrun


class FakeBucket:
    """A folder standing in for gs://bucket/state."""

    def __init__(self, path):
        self.path = path
        self.url = "fake://" + path
        self.held = ""
        self.uploads = []

    def _p(self, rel):
        return os.path.join(self.path, *rel.split("/"))

    def listing(self):
        out = {}
        for dirpath, _, files in os.walk(self.path):
            for f in files:
                p = os.path.join(dirpath, f)
                rel = os.path.relpath(p, self.path).replace(os.sep, "/")
                out[rel] = cloudrun.md5_b64(p)
        return out

    def download(self, rel, path):
        shutil.copyfile(self._p(rel), path)

    def upload(self, path, rel):
        os.makedirs(os.path.dirname(self._p(rel)), exist_ok=True)
        shutil.copyfile(path, self._p(rel))
        self.uploads.append(rel)

    def delete(self, rel):
        os.remove(self._p(rel))

    def lock(self, holder):
        if self.held:
            raise cloudrun.Locked(self.held)
        self.held = holder

    def unlock(self):
        self.held = ""

    def lock_holder(self):
        return self.held


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


def read(path):
    with open(path) as fh:
        return fh.read()


@pytest.fixture
def setup(tmp_path):
    remote = tmp_path / "bucket"
    work = tmp_path / "work"
    work.mkdir()
    write(str(remote / "harp-library" / "2026-09" / "a.geojson"), "lib")
    write(str(remote / "data" / "staging" / "old.txt"), "old")
    write(str(remote / "data" / "tracemark" / "ledger-x.json"), "{}")
    return FakeBucket(str(remote)), str(work)


def test_success_pulls_runs_and_pushes_changes(setup):
    bucket, work = setup

    def runner(cmd, cwd):
        assert read(os.path.join(cwd, "harp-library", "2026-09",
                                 "a.geojson")) == "lib"
        write(os.path.join(cwd, "data", "outbox", "new.txt"), "new")
        os.remove(os.path.join(cwd, "data", "staging", "old.txt"))
        write(os.path.join(cwd, "tools", "x.py"), "code, not state")
        return 0

    code = cloudrun.execute(bucket, ["harp", "run"], work, runner=runner,
                            log=lambda *_: None)
    assert code == 0
    listing = bucket.listing()
    assert "data/outbox/new.txt" in listing
    assert "data/staging/old.txt" not in listing
    assert not any(k.startswith("tools/") for k in listing)
    assert bucket.uploads == ["data/outbox/new.txt"]   # unchanged not resent
    assert bucket.held == ""


def test_failure_copies_nothing_back(setup):
    bucket, work = setup
    before = bucket.listing()

    def runner(cmd, cwd):
        write(os.path.join(cwd, "data", "outbox", "half.txt"), "half")
        return 2

    assert cloudrun.execute(bucket, ["harp", "run"], work, runner=runner,
                            log=lambda *_: None) == 2
    assert bucket.listing() == before
    assert bucket.held == ""


def test_failed_load_still_saves_the_ledger(setup):
    bucket, work = setup

    def runner(cmd, cwd):
        write(os.path.join(cwd, "data", "tracemark", "ledger-x.json"),
              '{"rows": 5}')
        return 1

    assert cloudrun.execute(bucket, ["tracemark", "load", "--go"], work,
                            runner=runner, log=lambda *_: None) == 1
    assert read(os.path.join(bucket.path, "data", "tracemark",
                             "ledger-x.json")) == '{"rows": 5}'


def test_ledger_goes_up_first(setup):
    bucket, work = setup

    def runner(cmd, cwd):
        write(os.path.join(cwd, "data", "outbox", "a.txt"), "a")
        write(os.path.join(cwd, "data", "tracemark", "ledger-x.json"), "1")
        return 0

    cloudrun.execute(bucket, ["tracemark", "load", "--go"], work, runner=runner,
                     log=lambda *_: None)
    assert bucket.uploads[0] == "data/tracemark/ledger-x.json"


def test_held_lock_stops_the_run(setup):
    bucket, work = setup
    bucket.held = "another run"
    ran = []
    code = cloudrun.execute(bucket, ["harp", "run"], work,
                            runner=lambda c, cwd: ran.append(c) or 0,
                            log=lambda *_: None)
    assert code == 75 and not ran
    assert bucket.held == "another run"


def test_break_lock(setup):
    bucket, work = setup
    bucket.held = "a dead run"
    code = cloudrun.execute(bucket, ["harp", "run"], work,
                            runner=lambda c, cwd: 0, log=lambda *_: None,
                            break_lock=True)
    assert code == 0 and bucket.held == ""


def test_commands():
    assert cloudrun.command_for(["export", "2026-09"])[1:] == [
        "tools/tracemark_export.py", "2026-09"]
    assert cloudrun.command_for(["harp", "run", "x"])[1:] == [
        "-m", "harp.cli", "run", "x"]
    with pytest.raises(SystemExit):
        cloudrun.command_for(["rm", "-rf"])


def test_only_state_is_state():
    assert cloudrun.is_state("data/intake/x.csv")
    assert cloudrun.is_state("harp-quarantine/run/a")
    assert not cloudrun.is_state("tools/data/x")
    assert not cloudrun.is_state("data/__pycache__/x.pyc")


# ─────────────────── 0.70.0: lock wait, pipeline, package, live ───────────

class ObjBucket(FakeBucket):
    """FakeBucket plus the objects outside the state prefix."""

    def __init__(self, path):
        super().__init__(path)
        self.objects = {}

    def get_text(self, key):
        return self.objects.get(key)

    def put_text(self, key, text, content_type="application/json"):
        self.objects[key] = text

    def put_file(self, path, key):
        with open(path, encoding="utf-8", errors="replace") as fh:
            self.objects[key] = fh.read()


@pytest.fixture
def obj(tmp_path):
    remote = tmp_path / "bucket"
    work = tmp_path / "work"
    work.mkdir()
    write(str(remote / "data" / "intake" / "monthly" / "2026-11" /
              "2026-11-001" / "deliveries.xlsx"), "x")
    return ObjBucket(str(remote)), str(work)


def fake_harp(library_state="pending", exits=None):
    """A runner standing in for HARP: `run` writes a run folder with a
    status.json; every call is remembered."""
    calls = []
    exits = exits or {}

    def runner(cmd, cwd):
        words = [c for c in cmd[1:]]
        calls.append(words)
        if "harp.cli" in words:
            # Every harp command the job builds must be one harp accepts:
            # the first cloud run failed on `run ... --config X`.
            from harp.cli import build_parser
            build_parser().parse_args(words[words.index("harp.cli") + 1:])
        if "run" in words and "harp.cli" in words:
            month = words[words.index("--month") + 1]
            write(os.path.join(cwd, "data", "outbox",
                               month + "_run-20261204-091240", "status.json"),
                  json.dumps({"state": "done",
                              "library_state": library_state}))
        for key, code in exits.items():
            if key in words:
                return code
        return 0
    return runner, calls


import json  # noqa: E402


def test_lock_wait_queues_behind_a_run(setup):
    bucket, work = setup
    bucket.held = "another run"
    slept = []

    def sleep(s):
        slept.append(s)
        if len(slept) == 2:
            bucket.held = ""            # the other run finishes
    code = cloudrun.execute(bucket, ["harp", "run"], work,
                            runner=lambda c, cwd: 0, log=lambda *_: None,
                            lock_wait=600, sleep=sleep)
    assert code == 0 and slept == [30, 30]


def test_lock_wait_gives_up(setup):
    bucket, work = setup
    bucket.held = "stuck"
    code = cloudrun.execute(bucket, ["harp", "run"], work,
                            runner=lambda c, cwd: 0, log=lambda *_: None,
                            lock_wait=60, sleep=lambda s: None)
    assert code == 75


def test_pipeline_runs_only_the_month_by_default(obj):
    bucket, work = obj
    runner, calls = fake_harp()
    code = cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-001",
                                     "--by", "honey@harmacpacific.com"],
                            work, runner=runner, log=lambda *_: None)
    assert code == 0
    assert len(calls) == 1 and calls[0][2:5] == ["--config", "harmac-dev", "run"]
    assert "data/outbox/2026-11_run-20261204-091240/status.json" in \
        bucket.listing()
    acts = [json.loads(v) for k, v in bucket.objects.items()
            if k.startswith("activity/")]
    assert {a["action"] for a in acts} == {"run started", "run finished"}
    assert any(a["who"] == "honey@harmacpacific.com" for a in acts)


def test_pipeline_auto_approve_promotes_a_clean_month(obj):
    bucket, work = obj
    bucket.objects["config/settings.json"] = json.dumps({"auto_approve": True})
    runner, calls = fake_harp("pending")
    assert cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-001"],
                            work, runner=runner, log=lambda *_: None) == 0
    assert any("promote" in c for c in calls)
    assert not any("tools/tracemark_load.py" in c for c in calls)


def test_pipeline_never_promotes_quarantine(obj):
    bucket, work = obj
    bucket.objects["config/settings.json"] = json.dumps(
        {"auto_approve": True, "auto_load": True})
    runner, calls = fake_harp("quarantine")
    cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-001"], work,
                     runner=runner, log=lambda *_: None)
    assert not any("promote" in c for c in calls)
    assert not any("tools/tracemark_load.py" in c for c in calls)


def test_pipeline_auto_load_exports_and_loads_the_target(obj):
    bucket, work = obj
    bucket.objects["config/settings.json"] = json.dumps(
        {"auto_approve": True, "auto_load": True, "load_target": "harmac-tst"})
    runner, calls = fake_harp("pending")
    cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-001"], work,
                     runner=runner, log=lambda *_: None)
    load = [c for c in calls if "tools/tracemark_load.py" in c]
    export = [c for c in calls if "tools/tracemark_export.py" in c]
    assert export and export[0][-1] == "2026-01..2026-11"
    assert load and load[0][-3:] == ["--config", "harmac-tst", "--go"]


def test_pipeline_failed_load_still_saves(obj):
    bucket, work = obj
    bucket.objects["config/settings.json"] = json.dumps(
        {"auto_approve": True, "auto_load": True})
    runner, _ = fake_harp("pending", exits={"tools/tracemark_load.py": 1})
    code = cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-001"],
                            work, runner=runner, log=lambda *_: None)
    assert code == 1
    assert "data/outbox/2026-11_run-20261204-091240/status.json" in \
        bucket.listing()


def test_pipeline_missing_submission(obj):
    bucket, work = obj
    runner, calls = fake_harp()
    code = cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-009"],
                            work, runner=runner, log=lambda *_: None)
    assert code == 2 and not calls


def test_pipeline_passes_run_switches_through(obj):
    bucket, work = obj
    runner, calls = fake_harp()
    cloudrun.execute(bucket, ["pipeline", "2026-11", "2026-11-001", "--",
                              "--service", "legacy"], work, runner=runner,
                     log=lambda *_: None)
    assert calls[0][-2:] == ["--service", "legacy"]


def test_package_writes_packages_and_result(obj):
    bucket, work = obj
    write(os.path.join(bucket.path, "data", "intake", "monthly", "2026-10",
                       "lots.xlsx"), "lots")
    bucket.objects["portal/requests/r1/request.json"] = json.dumps(
        {"lots": ["HAN-268", "SAMW-36"], "month": "2026-10",
         "by": "honey@harmacpacific.com"})

    def runner(cmd, cwd):
        assert cmd[cmd.index("lot") + 1] == "data/intake/monthly/2026-10"
        write(os.path.join(cwd, "data", "outbox", "lots", "HAN-268",
                           "lot-HAN-268.geojson"), "{}")
        return 0
    code = cloudrun.execute(bucket, ["package", "r1"], work, runner=runner,
                            log=lambda *_: None)
    assert code == 0
    res = json.loads(bucket.objects["portal/requests/r1/result.json"])
    assert res["state"] == "failed"            # SAMW-36 was not made
    assert res["lots"]["HAN-268"]["ok"] is True
    assert res["lots"]["SAMW-36"]["ok"] is False
    assert "portal/requests/r1/lot-HAN-268.geojson" in bucket.objects


def test_package_finds_a_lot_written_in_another_case(obj):
    bucket, work = obj
    write(os.path.join(bucket.path, "data", "intake", "monthly", "2026-07",
                       "lots.xlsx"), "lots")
    bucket.objects["portal/requests/r2/request.json"] = json.dumps(
        {"lots": ["SAMW-34", "ALB-19 B"], "month": "2026-07", "by": "x"})

    def runner(cmd, cwd):
        for name in ("Samw-34", "ALB-19 B"):
            write(os.path.join(cwd, "data", "outbox", "lots", name,
                               "lot-{}.geojson".format(name)), "{}")
        return 0
    cloudrun.execute(bucket, ["package", "r2"], work, runner=runner,
                     log=lambda *_: None)
    res = json.loads(bucket.objects["portal/requests/r2/result.json"])
    assert res["state"] == "done", res
    assert "portal/requests/r2/lot-SAMW-34.geojson" in bucket.objects


def test_lot_folder_prefers_files_in_the_month_folder(tmp_path):
    base = tmp_path / "data" / "intake" / "monthly"
    write(str(base / "2026-10" / "lots.xlsx"), "x")
    os.makedirs(base / "2026-10" / "2026-10-002")
    write(str(base / "2026-05" / "2026-05-001" / "lots.xlsx"), "x")
    write(str(base / "2026-05" / "2026-05-002" / "lots.xlsx"), "x")
    assert cloudrun._lot_folder(str(tmp_path), "2026-10") == \
        "data/intake/monthly/2026-10"
    assert cloudrun._lot_folder(str(tmp_path), "2026-05") == \
        "data/intake/monthly/2026-05/2026-05-002"
    assert cloudrun._lot_folder(str(tmp_path), "2026-12") == ""


def test_live_progress_copies_log_and_status(obj):
    bucket, work = obj
    live = cloudrun.LiveProgress(bucket, work, "exec-1", ["harp", "run"],
                                 interval=999, who="me")
    live.start()
    write(os.path.join(work, cloudrun.LIVE_LOG), "line one\n")
    write(os.path.join(work, "data", "outbox", "2026-11_run-x",
                       "status.json"), '{"stage": "detect"}')
    live.tick()
    assert bucket.objects["live/exec-1/log.txt"] == "line one\n"
    assert json.loads(bucket.objects["live/exec-1/status.json"])["stage"] == \
        "detect"
    live.stop(0)
    meta = json.loads(bucket.objects["live/exec-1/meta.json"])
    assert meta["state"] == "finished" and meta["exit"] == 0
    assert meta["who"] == "me"


def test_live_log_is_not_state():
    assert not cloudrun.is_state(cloudrun.LIVE_LOG)


def test_load_exports_then_loads_in_one_execution(obj):
    bucket, work = obj
    runner, calls = fake_harp()
    code = cloudrun.execute(bucket, ["load", "harmac-tst", "--from", "2026-01",
                                     "--to", "2026-10", "--by", "m@ngis.ie"],
                            work, runner=runner, log=lambda *_: None)
    assert code == 0
    assert calls[0][-1] == "2026-01..2026-10"
    assert calls[1][-4:] == ["load", "--config", "harmac-tst", "--go"]


def test_load_plan_never_passes_go(obj):
    bucket, work = obj
    runner, calls = fake_harp()
    cloudrun.execute(bucket, ["load", "harmac-dev", "--plan", "--to",
                              "2026-10"], work, runner=runner,
                     log=lambda *_: None)
    assert calls[1][-3:] == ["plan", "--config", "harmac-dev"]
    assert "--go" not in calls[1]


def test_load_stops_if_export_fails(obj):
    bucket, work = obj
    runner, calls = fake_harp(exits={"tools/tracemark_export.py": 3})
    code = cloudrun.execute(bucket, ["load", "harmac-dev"], work,
                            runner=runner, log=lambda *_: None)
    assert code == 3 and len(calls) == 1


def test_pipeline_all_merges_every_send_and_pins_detection(obj):
    bucket, work = obj
    base = os.path.join(bucket.path, "data", "intake", "monthly", "2026-11")
    write(os.path.join(base, "2026-11-001", "SOURCE.xlsx"), "first")
    write(os.path.join(base, "2026-11-001", "lots.xlsx"), "lots")
    write(os.path.join(base, "2026-11-002", "SOURCE.xlsx"), "second")
    write(os.path.join(bucket.path, "harp-library", "2026-11",
                       "harvest-2026-11.geojson"),
          json.dumps({"metadata": {"detection_run_id": "fw-20261201"},
                      "features": []}))
    seen = {}

    def runner(cmd, cwd):
        if "run" in cmd:
            folder = cmd[cmd.index("run") + 1]
            seen["cmd"] = cmd
            seen["files"] = sorted(os.listdir(os.path.join(cwd, folder)))
            with open(os.path.join(cwd, folder, "SOURCE.xlsx")) as fh:
                seen["source"] = fh.read()
        return 0
    cloudrun.execute(bucket, ["pipeline", "2026-11", "all"], work,
                     runner=runner, log=lambda *_: None)
    assert {"SOURCE.xlsx", "lots.xlsx"} <= set(seen["files"])
    assert seen["source"] == "second"            # the later send wins
    assert seen["cmd"][-2:] == ["--detection-run", "fw-20261201"]
    # the merged folder is not state
    assert not any(k.startswith("_merged") for k in bucket.objects)


def test_lot_folder_skips_a_late_send_with_no_lot_list(tmp_path):
    base = tmp_path / "data" / "intake" / "monthly"
    write(str(base / "2026-11" / "2026-11-001" / "lots.xlsx"), "x")
    write(str(base / "2026-11" / "2026-11-002" / "advice.pdf"), "x")
    assert cloudrun._lot_folder(str(tmp_path), "2026-11") == \
        "data/intake/monthly/2026-11/2026-11-001"
