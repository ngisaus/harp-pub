"""Cloud Function shim.

Deliberately thin. It parses the trigger and calls the same code the CLI calls,
so there is no separate cloud codepath to drift out of sync.

Deploy:

    gcloud functions deploy harp-ften-pull \
      --gen2 --runtime=python310 --region=us-west1 \
      --source=. --entry-point=entrypoint \
      --trigger-topic=harp-ften-pull \
      --set-env-vars=HARP_CONFIG=harmac-prd \
      --memory=2Gi --timeout=3600s --ingress-settings=internal-only
"""

import base64
import json
import os

from harp import cli, config


def entrypoint(event, context=None):
    """Pub/Sub trigger. Message body is the CLI argument list.

        {"args": ["ften", "pull", "--client", "00158809", "--since", "2025-07-01"]}
    """
    payload = {}
    if event and "data" in event:
        payload = json.loads(base64.b64decode(event["data"]).decode())

    args = payload.get("args") or ["ften", "pull"]
    cfg_name = payload.get("config") or os.environ.get("HARP_CONFIG")
    if cfg_name:
        args = ["--config", cfg_name] + args

    code = cli.main(args)
    if code != 0:
        raise RuntimeError(f"harp exited {code}")
    return "ok"


def http_entrypoint(request):
    """HTTP trigger, for manual runs and testing."""
    payload = request.get_json(silent=True) or {}
    args = payload.get("args") or ["runs"]
    cfg_name = payload.get("config") or os.environ.get("HARP_CONFIG")
    if cfg_name:
        args = ["--config", cfg_name] + args
    return {"status": "ok" if cli.main(args) == 0 else "error"}
