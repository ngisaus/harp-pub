"""Start the console or the portal.

    python -m harp.web console [--port 8080]
    python -m harp.web portal  [--port 8080]

Local development, with a folder standing in for the bucket and no job:

    set HARP_STORE=C:\\harp-bucket
    set HARP_WEB_LOCAL_USER=michael.sample@ngis.ie
    py -m harp.web console --port 8081
"""

from __future__ import annotations

import argparse
import os
import sys


def build(kind: str):
    from harp.web import jobs, settings
    from harp.web.data import Data
    from harp.web.store import open_store
    cfg = settings.load()
    if not cfg.store:
        raise SystemExit("HARP_STORE is not set (gs://bucket or a folder)")
    store = open_store(cfg.store)
    runner = jobs.CloudRunJobs(cfg.job) if cfg.job else None
    if runner is None and not cfg.on_cloud_run:
        runner = jobs.FakeJobs()            # local: remembers, starts nothing
    data = Data(store, cfg, runner)
    if kind == "console":
        from harp.web.console import create_app
    else:
        from harp.web.portal import create_app
    return create_app(cfg, data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m harp.web")
    ap.add_argument("kind", choices=("console", "portal"))
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("PORT", "8080")))
    ap.add_argument("--host", default="0.0.0.0" if os.environ.get(
        "K_SERVICE") else "127.0.0.1")
    a = ap.parse_args(argv)
    import uvicorn
    uvicorn.run(build(a.kind), host=a.host, port=a.port,
                proxy_headers=True, forwarded_allow_ips="*",
                log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
