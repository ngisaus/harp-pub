# The harvest detection service - investigation brief

v0.1 · 2 November 2026 · Michael Sample. For a new conversation picking this
up. Everything below was observed read-only from `eo-sandbox` on 2 November,
unless marked otherwise.

---

## 1. Why this matters

HARP and Landing (Ahlstrom) both depend on DIST harvest detections. On
21 October the layer was rebuilt by hand and the answers changed: for Ahlstrom,
36% fewer detections and 41% less area inside its sourcing area (Landing's
measurement). Nothing recorded which version produced any past result. Rory
wants one consistent source for every downstream product; at present that
source is an unscheduled, unversioned, hand-loaded table in a sandbox project.

Michael's end goal: a shared library each application runs itself, rather than
a dependency on a fragile external service.

## 2. What the service is

![flow](detection_flow.png)

Four parts, all in `eo-sandbox` (project number 183302365043):

| Part | What | Owner, date |
|---|---|---|
| Front door | `harmac-api-test`, Cloud Run, Node.js. HARP uploads a search area to `/upload/process`, polls, downloads the result. Firestore `ngis-harmac-test` tracks jobs. Image `gcr.io/eo-sandbox/harmac-api-test` (built 26 Aug, source tarball `gs://eo-sandbox_cloudbuild/source/1787762926.789447-d84aae6c4bec41ac96851abfc50d4cfd.tgz`). | Zafer, 26 Aug, unchanged since |
| Doorbell | Bucket `ngis-harmac-sandbox-tst-inbound` notifies Pub/Sub topic `harmac-upload-alerts` | - |
| Worker | `harmac-geojson-processor`, Cloud Function gen2, Python 3.11, entry point `process_harvest_polygons_trigger`. Env: `HARVEST_POLYS_TABLE=eo-sandbox.harmac.harvest_polys`, output bucket `ngis-harmac-sandbox-tst-outputs`. Source `gs://gcf-v2-sources-183302365043-us-west1/harmac-geojson-processor/function-source.zip`. Reports to `dashboard-api-test-195847523656.us-central1.run.app` (another project Michael cannot see). | 27 Aug |
| The table | BigQuery `eo-sandbox.harmac.harvest_polys`. A saved copy, `harvest_polys_pre20261021`, made by Michael on 22 Oct, is the only surviving pre-rebuild version. **Do not delete it.** | - |

Both the front door and the worker run as the default compute service account.
The front door is open to unauthenticated callers (HARP submits without a
token). In plain terms, the service is a vending machine: it hands back the
detections in the table that fall inside the area and dates asked for. It
detects nothing itself.

Also present, possibly related: `bq-to-ee-asset-test` (function, Sep 2025,
copies BigQuery to an Earth Engine asset), datasets `tracemark_test` and
`sce_deforestation`, an empty bucket `eo-sandbox-harvest-poly-import`, and an
empty `ngis-tracemark-eo-dev-harvest-poly-export` in eo-dev.

## 3. Who fills the table

BigQuery audit logs (`InsertJob` on `harmac.harvest_polys`):

| When (UTC) | Who |
|---|---|
| 16 Oct 00:47 | james.dingle@ngis.ie |
| 20 Oct 20:42 | james.dingle@ngis.ie |
| 21 Oct 16:56 | james.dingle@ngis.ie - the rebuild |

The same sessions load Landing's copy,
`ngis-ahlstrom-tms-tst-uswe1.tracemark.harvest_polys`, minutes apart (00:41,
20:38, 21 Oct). One generator, one loader, two copies. Landing reads its copy
directly; HARP goes through the vending machine.

**Nothing in `eo-sandbox` generates the table**: no scheduler job, transfer,
pipeline or function writes it. Inherited documentation says three scripts run
by hand, originally on Evan's workstation (unverified). Where they run now is
unknown.

## 4. Status, 2 November

- Michael sent James a Teams message: what he found, that the generation would
  be safer in the cloud, an offer to help. **Not** a request for the scripts -
  Michael judged asking for them directly a step too far. Wait for James.
- Reverse-engineering the generator is set aside for now (unsanctioned, and
  would not match the existing method). Kept below as the option if it is
  wanted later.

## 5. Not yet done

1. **HARP's own impact.** Ahlstrom's numbers are not HARP's. Compare the two
   copies inside Harmac's area (BC and Washington). Column names `geo` and
   `date` come from Landing's note and need checking against the schema
   (`bq show --schema eo-sandbox:harmac.harvest_polys`):

       SELECT 'before' v, COUNT(*) n, ROUND(SUM(ST_AREA(geo))/10000) ha, MIN(DATE(date)) oldest, MAX(DATE(date)) newest
       FROM `eo-sandbox.harmac.harvest_polys_pre20261021`
       WHERE ST_X(ST_CENTROID(geo)) BETWEEN -130 AND -114 AND ST_Y(ST_CENTROID(geo)) BETWEEN 45.5 AND 60
       UNION ALL
       SELECT 'after', COUNT(*), ROUND(SUM(ST_AREA(geo))/10000), MIN(DATE(date)), MAX(DATE(date))
       FROM `eo-sandbox.harmac.harvest_polys`
       WHERE ST_X(ST_CENTROID(geo)) BETWEEN -130 AND -114 AND ST_Y(ST_CENTROID(geo)) BETWEEN 45.5 AND 60

2. **Are the two copies the same?** Compare `eo-sandbox.harmac.harvest_polys`
   with Landing's copy (counts, extent, newest date). Landing's note says its
   copy is continental; the extent of the eo-sandbox one is not measured.
3. **HARP's own record.** HARP keeps every raw detection response
   (`detections-raw-*.csv`, `DIST_UNION_*`, `DIST_DATES_*` under each run's
   `2-detection` folder). Comparing September's responses with October's for the
   same areas shows the change from the consumer's side.
4. **Read the code.** Download, read only, never run (its settings point at the
   live Firestore and buckets):

       gcloud storage cp gs://gcf-v2-sources-183302365043-us-west1/harmac-geojson-processor/function-source.zip worker.zip
       gcloud storage cp gs://eo-sandbox_cloudbuild/source/1787762926.789447-d84aae6c4bec41ac96851abfc50d4cfd.tgz front-door.tgz

   Expected: a spatial and date filter on `harvest_polys`, possibly a union and
   date attachment (HARP receives `DIST_UNION` and `DIST_DATES` files).
5. **Tell Zafer** the front door is unauthenticated, if Michael decides to.

## 6. If the generator is ever rebuilt

DIST is almost certainly NASA's OPERA DIST-ALERT: free 30 m disturbance rasters
for North America, from Earthdata. A rebuild: download tiles for the area and
dates, keep confirmed vegetation loss above a confidence level inside a forest
mask, vectorise, drop small polygons, attach dates. Moderate work. The hard part
is matching the existing recipe; the two saved versions of the table make that
measurable - tune until the old table is reproduced, then the new one, and the
difference in settings is what changed on 21 October.

Target shape, either:
- one table in a shared project (the `tracemark-eo` folder exists for this),
  generated on a schedule in the cloud, versioned, with each client's service
  account granted read access; or
- a shared library each application runs itself (Michael's preference).

## 7. Sources

- `eo-sandbox` inventory and round-two reads, 2 November (Michael's terminal).
- `HARVEST_LAYER_PROVENANCE.md` from the Landing thread (the Ahlstrom analysis;
  fuller working in `docs/INCIDENT_2026-10-21_harvest_layer.md` in the Landing
  repo).
- Decisions log 1.17, 2 November.
