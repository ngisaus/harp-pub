# HARP cloud deployment - handover

v0.2 · 2 November 2026. Where the move to GCP stands, for picking up in a new
session. Supersedes v0.1 (26 October). The operating procedure is
`cloud/README.md`; the why is the decisions log, 2 November.

---

## Where things are

| Deployment | Where | State |
|---|---|---|
| Local | Michael's laptop, `Validator-X\harp` | 0.65.0, committed. The only one that loads TraceMark. |
| Dev | `ngis-tracemark-eo-dev` | 0.65.0 image, Cloud Run job `harp`, state migrated. Export proven identical to the laptop's. |
| Prod | `ngis-tracemark-eo-prd` | Setup step only (bucket, service account, image store). No image, no job. |

- **One codebase.** `harp/cloudrun.py` and `cloud/` are the only additions;
  nothing local uses them. `harp-cloud` (a temporary second copy) was deleted.
- **250 tests** pass.
- **Bucket:** `gs://ngis-tracemark-eo-dev-harp/state` - `data`, `harp-library`,
  `harp-quarantine`. Versioning on. Also holds `data/outbox/tracemark_cloud`,
  the comparison export.
- **Service accounts:** `harp-runner@ngis-tracemark-eo-dev.iam.gserviceaccount.com`,
  `harp-runner@ngis-tracemark-eo-prd.iam.gserviceaccount.com`.
- **Image:** `us-west1-docker.pkg.dev/ngis-tracemark-eo-dev/harp/harp:0.65.0`,
  built by Cloud Build. Python 3.13, Tesseract, Poppler, wheels for eudr_clean
  0.5.9, eudr_geojson 0.5.0, bcparcel 0.3.0. Not in it: ngis-eo (HARP never
  calls it), tracemark-eo (never imported).

## How a run works

Each execution takes a lock object, copies the state down, runs one command,
copies back what changed (new and changed files up, removed files deleted) and
releases the lock. A failed command copies nothing back - except `tracemark`,
whose ledger always goes back up, first.

    gcloud run jobs execute harp --region us-west1 --project ngis-tracemark-eo-dev --wait --args=status
    gcloud run jobs execute harp ... --args="export,2026-01..2026-09,--out,data/outbox/tracemark_cloud"
    gcloud run jobs execute harp ... --args=tracemark,plan,--config,harmac-tst

Commands: `harp ...`, `export ...`, `tracemark plan|load|replies ...`,
`check ...`, `status`. Logs:

    gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=harp" --project ngis-tracemark-eo-dev --limit 60 --format "value(textPayload)" --freshness 30m

## Waiting on others

- **James** (asked 2 November): for both service accounts,
  `bigquery.dataEditor` on `tracemark_integration` and `bigquery.jobUser` in
  the Harmac TraceMark project each loads (dev → TEST or DEV, his call;
  prd → PRD); Earth Engine through `eo-sandbox`. Until then the cloud can
  export but not load, and the species step will fail.
- **Detection service** (`harmac-api-test`): open to unauthenticated callers,
  so the cloud reaches it as the laptop does - no grant needed. If it is ever
  locked, HARP will need to send an identity token. The harvest layer behind it
  is a separate concern: `Harvest_Detection_Service_Investigation_v0_1.md`.

## Next, in order

1. **October side by side.** Run October on the laptop. Then
   `setup.ps1 -Step migrate`, run it in dev, compare (the comparison used on
   2 November: every row of the three tables, ignoring `created_at`/`created_by`).
   Load the laptop's result only.
2. **First cloud load**, once James has granted dev and October matches:
   `tracemark,plan` then `tracemark,load,--go` against the target James names.
   The laptop stops loading that target from then on.
3. **Prod for 13 November:** `-Step promote -From ngis-tracemark-eo-dev`
   (untested: check the copy lands), `-Step job`, `-Step migrate`, a
   `tracemark` section in `harmac-prd.yaml`, first PRD load.
4. **Before October:** Michael's decision on whether BC/WA register geometry
   skips the cleaner.

## Lessons from the deployment (2 November)

- gcloud on Windows: `--exclude` patterns are mangled by the `.cmd` wrapper.
  Do the skipping with robocopy into a holding folder and upload that.
- Parallel uploads of large files drop on a home connection. Throttle with
  `CLOUDSDK_STORAGE_PROCESS_COUNT=1`, `CLOUDSDK_STORAGE_THREAD_COUNT=4`.
- `gcloud builds submit` applies `.gitignore` unless the folder has its own
  `.gcloudignore`; it silently dropped the reference CSVs and the wheels.
- A brand-new service account takes a minute before it can be granted access.
- A captured-output script must not treat "already exists" in build logs as a
  resource that exists.

## Open small bugs to fold in

The run folder chosen by name, declared plots dated after their lot, the FPA
probe's count message. `functions/main.py` and `terraform/README.md` predate the
cloud design and should be removed or rewritten.
