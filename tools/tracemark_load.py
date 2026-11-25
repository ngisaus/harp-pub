"""Write the exported TraceMark tables to BigQuery, and read what TraceMark did with them.

    python tools/tracemark_load.py plan
    python tools/tracemark_load.py load            # a plan; nothing written
    python tools/tracemark_load.py load --go       # writes
    python tools/tracemark_load.py replies

Run `tools/tracemark_export.py` first: this reads its output folder. The
target project and dataset come from the config's `tracemark` section; a
config without one cannot be written from. Needs `google-cloud-bigquery` and
a `gcloud auth application-default login` as the account with access.

What is written, and why only that, is in `harp/tracemark_bq.py`.
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from harp import config as config_stage                          # noqa: E402
from harp import tracemark_bq as tbq                             # noqa: E402


def target(cfg) -> tuple:
    tm = (cfg.raw or {}).get("tracemark") or {}
    project, dataset = tm.get("project"), tm.get("dataset")
    if not project or not dataset:
        raise SystemExit("config {} has no tracemark project and dataset - "
                         "nothing can be written from it".format(cfg.label))
    ledger = tm.get("ledger") or os.path.join(
        "data", "tracemark", "ledger-{}-{}.json".format(project, dataset))
    return project, dataset, ledger


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["plan", "load", "replies"])
    ap.add_argument("--config", default="harmac-dev")
    ap.add_argument("--export", default="data/outbox/tracemark",
                    help="the exporter's output folder")
    ap.add_argument("--go", action="store_true",
                    help="write. Without it, load only shows the plan")
    ap.add_argument("--force", action="store_true",
                    help="write even though the ledger is empty and the "
                         "target is not")
    ap.add_argument("--resend-changed-shipments", action="store_true",
                    help="send shipments that changed since they were sent, "
                         "as a new version. This restarts their DDS")
    ap.add_argument("--since", default="",
                    help="replies: read from this timestamp, not the last")
    ap.add_argument("--out", default="data/tracemark/replies")
    args = ap.parse_args(argv)

    cfg = config_stage.load(args.config)
    project, dataset, ledger = target(cfg)

    if args.action == "replies":
        return tbq.replies(project, dataset, ledger, args.out,
                           since=args.since)
    return tbq.load(args.export, project, dataset, ledger,
                    go=(args.action == "load" and args.go),
                    force=args.force,
                    resend_changed_shipments=args.resend_changed_shipments)


if __name__ == "__main__":
    raise SystemExit(main())
