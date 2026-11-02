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
