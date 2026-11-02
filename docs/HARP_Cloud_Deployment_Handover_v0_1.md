# HARP cloud deployment — handover

26 October 2026. Where the move to GCP stands, for picking up in a new
session. Design doc §13 steps 4-5 hold the plan; decisions log 26 October
holds the why.

---

## Where things are

- **HARP 0.64.0**, 242 tests passing. The export follows the TraceMark team's
  adjustments (Supplier type, regions blank where there is geometry,
  harvest area → supplier linkages, `created_at` stamped at load), plus chip
  pile linkages. Shipment advices are read from the intake folder by default.
- **A reload of DEV offered for Thursday's Harmac demo (29 October).**
  Exported 26 October; tables zipped for the team. The plan: sce_base 87
  new (Supplier), 9,236 changed, 11 unchanged, 87 gone (old SupplySource,
  not deleted); batches and shipments all unchanged. 9,323 rows to write.
  Loaded only if the team agrees: `python tools/tracemark_load.py load --go`.
  27 October: Sarah has the product species (grade spec ranges) and the 4 ha
  buffer for the 13 Mosaic points is hers; lots showing 0 plots is a
  TraceMark roll-up bug she is fixing. Still open: does a reload update or
  duplicate records?
  28 October: the demo environment is TEST, not DEV. Open with the TraceMark
  team: load the 0.64.0 tables into TEST; DDS locked to EU destinations;
  GeoJSON export issues (decisions log 28 October).
- **Docs:** design 1.9.0, decisions log 1.16, ingestion schema v1.2 (md and
  pdf).
- **Deployment agreed with James:** two HARP deployments.
  - `ngis-tracemark-eo-dev` → loads Harmac TraceMark DEV (TEST: James to say).
  - `ngis-tracemark-eo-prd` → loads Harmac TraceMark PRD, only images proven
    in dev.
- **Michael is Owner on both projects.** Billing on (account
  `016848-B1794F-59DD45`). Region `us-west1`.

## What eo-dev holds (checked 26 October)

| | |
|---|---|
| Project number | 928211950820 |
| APIs on | BigQuery family, Earth Engine, Cloud Storage, Logging, Monitoring, Cloud Run (enabled 26 Oct) |
| APIs off | Artifact Registry - enable it |
| Buckets | `ngis-tracemark-eo-dev-harvest-poly-export` (US-WEST1). Not HARP's; leave it alone. Possibly the detection layer's export - ask Zafer |
| Cloud Run | none |
| Service accounts | default compute only |

eo-prd not yet inspected; run the same six commands against it.

## The approach

One container, run as a Cloud Run job.

1. On start: take a lock object in the bucket. If one is held, stop.
2. Copy state down: `harp-library`, `harp-quarantine`, `data/` (intake,
   inbox, staging, outbox, rejects, manifest, tracemark ledger and replies),
   caches.
3. Run an ordinary HARP command, given as the job's arguments: `run`,
   `promote`, `tools/tracemark_export.py`, `tools/tracemark_load.py`.
4. Copy changed state back up, and release the lock. After a load, the
   ledger goes up immediately - it is the only record of what TraceMark
   holds.

HARP's own code barely changes. `functions/main.py` (an old Cloud Function
shim) and `terraform/README.md` (notes adapted from Billerud) predate this
and need revising or removing.

Executing a step:

    gcloud run jobs execute harp --region us-west1 --project ngis-tracemark-eo-dev --args="..."

The approval gate stays with Michael. The monthly drop is copied into the
bucket by hand until the intake front end exists.

## Waiting on Michael's machine

1. **State size**, which sets the job's memory (Cloud Run disk is in memory):

       foreach ($d in "data","harp-library","harp-quarantine") { "{0}  {1:N0} MB" -f $d, ((Get-ChildItem $d -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum/1MB) }

   If it is large, mount the bucket with Cloud Storage FUSE instead of
   copying.
2. **Where the NGIS libraries come from** (`eudr-clean`, `eudr-geojson`,
   `ngis-eo`, `tracemark-eo`; not on PyPI):

       pip show eudr-clean eudr-geojson ngis-eo tracemark-eo
       pip freeze | Select-String "eudr|ngis|tracemark"

## Waiting on others

- **James:**
  - grant each service account write on `tracemark_integration` once
    created (`bigquery.dataEditor` on the dataset, `bigquery.jobUser` on
    the project it runs jobs in);
  - say whether eo-dev loads TEST directly;
  - Earth Engine for the service account - is eo-dev registered, or go
    through `eo-sandbox` as Michael's login does now.
- **Zafer** (meeting 27 October):
  - the detection layer rebuild of 21 October (16:56 UTC, about 35-40% fewer
    historical detections) - intended? which version does October use? If
    the new one, do January-September need re-running?
  - can an eo-dev service account call `harmac-api-test`, or is it open?
    (HARP sends a bearer token only if one is configured.)
  - what is `ngis-tracemark-eo-dev-harvest-poly-export`?
- **Michael:** whether registry geometry is exempt from the cleaner - before
  the October run.

## Build order, next session

1. The two answers above from Michael's machine.
2. Dockerfile: Python, HARP with `gcp,geo,ocr,pdf,xlsx` extras, NGIS
   libraries, Tesseract, Poppler. Built and tested locally first.
3. The state wrapper (lock, sync down, run, sync up), with tests.
4. Setup commands for eo-dev: Artifact Registry repo, bucket, service
   account, Cloud Run job. Michael runs them.
5. Migrate January-September state into the eo-dev bucket.
6. A trial `run` of an already-promoted month in eo-dev, compared with the
   laptop's.
7. Service account names to James.
8. October: locally and in eo-dev, compared; load the local result.
9. eo-prd, the same way, for 13 November.

Open small bugs to fold in: the run folder chosen by name, declared plots
dated after their lot, the FPA probe's count message.
