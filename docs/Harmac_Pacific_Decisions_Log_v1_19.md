# Harmac Pacific — decisions log

What was decided, when, by whom, and why. Kept so a decision does not have to be
reconstructed from a conversation later, and so a reversal is visible as a
reversal.

Newest first.

| | |
|---|---|
| Version | 1.19 |
| Date | 25 November 2026 |

Version increments whenever a decision is added or reversed.

---

## 25 November 2026 — October completed; four faults found by a rerun; HARP in Harmac's dev project

**October rerun with what Harmac had added to SharePoint unannounced.** A
search of their SharePoint by creation date found 17 files HARP did not have:
13 Mosaic per-boom GeoJSONs (producer declarations), Alta's Washington FP
notifications, Report A (Washington permits by supplier), the October boom
sales list, a HAN-251 lot details sheet, and four shipment advices (HAN-268,
HANK-102, HANK-103, SAMW-36, shipped 27 October). The private timber mark
extract is still missing. The delivery summary was checked: unchanged.

- **Rerun on the legacy service** (Michael), because January-October in
  TraceMark were built with it; Fellwatch from November, the first month
  TraceMark has not seen.
- **Alta's notifications and Report A held**, not run (Michael, on
  recommendation): no Washington supplier delivered chips in October (Alta
  delivered only in January and August; Manke every month but October), so
  their 183 permit units would have reached no delivery. Kept in
  `data/intake/held/2026-10` for the month their supplier delivers; ask Honey
  who sends Report A.
- **Result, loaded to DEV, TEST and PRD:** 2,451 harvest areas (the first
  run's 2,434 + 39 Mosaic declared - 23 detections they replace + 1); 67 real
  October lots and 38 supplier-month batches new; the 4 shipments (16 in
  all); October's batches updated with the Mosaic areas. Loaded in two steps
  the same afternoon: lots and shipments first, then the rerun's areas.
- **Left in TraceMark, for the TraceMark team to delete:** the 61 January lots
  loaded as October (`HAN-257:2026-10` and the rest) and the 23 replaced
  detections. HARP never deletes.

**Four faults found, fixed in HARP 0.67.3-0.68.0:**

1. **A client permit list was taken for the supplier register** (Alta's file
   has a Supplier column), and would have replaced HARP's register for the
   whole run. The register now needs `Supplier` and `Code`. A permit column
   needs a quarter Washington numbers, not half, so a multi-state list is read.
2. **Only the first tab of a multi-month lot list was read.** "January to Oct
   2026 Lot List.xlsx" gave January's lots as October's since 13 November; the
   real October lots were never seen. The month's tab is read now, and a
   workbook with no tab for the month is refused.
3. **One failing feature sent the whole month to the cleaner.** Six features
   failed; all 2,451 were reshaped, and only 923 of the first run's areas came
   through unchanged. Only failing features are cleaned now (October: 4 of
   2,451). **This narrows 19 November:** all geometry is still checked, and
   anything that fails is cleaned, registry or not; what passes is left as it
   is.
4. **A renumbered place got a new TraceMark identity.** Dropping 23 areas
   renumbered 339 identical ones. The export records the id each outline went
   out under (`data/tracemark/entity-ids.json`, seeded 25 November from the
   library as loaded) and reuses it. Also: a new OCR'd advice no longer renames
   a consignee (two Hankuk scans read "MEG." for "MFG,").

Without these the first rerun's plan would have added about 1,600 duplicate
harvest areas. Nothing was loaded until the plan matched what was expected.

**HARP in Harmac's dev project.** James granted `roles/admin` on
`ngis-harmac-tms-dev-uswe1` (24 Nov, expires 26 Dec). Design:
`HARP_Cloud_Design_v0_2.md` - the existing Cloud Run job reused; an admin
console (IAP; admins Michael and Zafer, viewers any `@ngis.ie` or
`@ngis.com.au` account) and a user portal (Harmac's Microsoft sign-in through
TraceMark's Firebase, pending James; six Harmac users); auto-approve and
auto-load as admin settings, off by default; Terraform for resources and
access (`cloud/terraform`, HARP 0.67.2). Email sender tabled. Branding
graphics received.

**Raised in the 24 November DSPA call (Sarah, Nathan, Paul):** no Harmac user
has logged in to TEST or PRD; Sarah is setting up email logins on TEST, and the
PRD Microsoft sign-in error is with James. Harmac appears to be a supplier to
customers who file their own DDS, not the operator, so TRACES may not be
needed; asked of Honey. Supplied polygons under 4 ha are to be kept as
polygons, not reduced to points.

---

## 19 November 2026 — Fix locally first; HARP moves into Harmac's TraceMark projects; all geometry is cleaned

**Michael.** Everything that can be finished locally is finished before any
further deployment work. HARP 0.67.0 collects it: the run folder chosen by its
own timestamp, `tracemark replies` reading TraceMark's ingestion tables, log
files without a header row recognised by their columns, progress written by
every run (`status.json`), the drop check giving a per-file checklist, declared
plots dated after their lot flagged, and dead files removed only where nothing
depends on them. Changes extend the existing functions rather than adding
parallel ones.

**All geometry is cleaned, registry geometry included.** Michael: *"All
geometry is suspect."* A register cannot be assumed to meet the EUDR standard
any more than a supplier can. The monthly cycle (`library.cycle`) already
cleaned everything; the registry exemption survived only in `validate.run`,
which nothing calls. It is removed. **This reverses 12 August** and closes the
open item of 21 October in the reversals table.

**Where HARP will live: Harmac's own TraceMark projects**, dev first
(`ngis-harmac-tms-dev-uswe1`), then TEST, opened to Harmac; PRD if wanted.
Same project as the tables it loads, so no cross-project grants; the client's
files stay with the client's data; and TraceMark's own sign-in already lives
there. The deployment in `ngis-tracemark-eo-dev` is retired once the move is
proven. HARP's pieces are separately named and touch nothing of TraceMark's.

- **Access checked (19 Nov):** Michael holds `tracemark.developer` and
  `tracemark.gis` in the dev project. Neither carries Cloud Run, bucket
  creation, Artifact Registry, Secret Manager or IAP. Asked James the same day
  for Owner (or near enough) on dev, and to promote to TEST and later PRD.
  Earth Engine is still needed for the species step.
- **Two front ends**, after Landing's pattern: an **admin console** for NGIS
  (runs, approval, the months board, TraceMark loads) and a **user portal** for
  Harmac (monthly upload, a per-file checklist, a readiness verdict, submit).
  Both behind IAP; the run folder is the single source of truth; neither page
  does the work. HARP's own look, not Landing's.
- **Open:** whether Harmac's users have Google accounts on their work
  addresses (IAP versus Identity Platform); whether a TraceMark load waits for
  an admin's approval (recommended) or runs automatically.

**Not changed, by decision:** WFP's supplier display name; lot ids repeating
across months (CHUN-45, taken as repeat orders); Harmac's destination codes;
Fellwatch batches stay MultiPolygon at 2 MB (13 November); repeated detections
across batches to be checked on October later. MOSAIC showing no harvest areas
of its own (its areas reach Harmac through DCT) is acceptable; an extra network
link is under consideration.

---

## 16 November 2026 — PRD reviewed; set up short of TEST

**Michael**, read-only review of https://harmac.tracemark.com after the
TraceMark team reported it running. The data is in and links end to end:
11,668 harvest areas, 87 suppliers, 4 chip piles, 2 baled storages, 5
destinations, 350 inbound and 750 outbound batches, 12 shipments, October
included. Against TEST:

- **Products** in PRD have no species and no EUDR Relevant flag and show
  Valid: No, so all 12 shipments sit at Investigate. TEST has both; the same
  shipments Pass there.
- **Assessments** have not run in PRD: all 11,668 Not Assessed. TEST: all Pass.

Both raised with the TraceMark team. **Open, TraceMark's display:** the
shipment Description column shows the HS code (`4703.21`) in TEST and PRD,
although HARP sends `item_description` as `pulp, <grade>`; a shipment entered
by hand displays correctly.

A standalone guide to writing TraceMark's integration tables, for anyone
building a similar feed, written the same day:
`TraceMark_Integration_Writers_Guide.md`.

---

## 13 November 2026 — Go-live: PRD loaded; Fellwatch adopted; the sync gate found

**PRD loaded from the laptop.** TraceMark's "promote TST to PRD" is a legacy
BigQuery function not ported to Postgres, so PRD is fed by HARP like DEV and
TEST. Config `harmac-tm-prd` (a copy of `harmac-tst`, project
`ngis-harmac-tms-prd-uswe1`), fresh ledger. January-October, 12,878 rows
(sce_base 11,766, production_batch 1,100, transaction 12), stamped 15:41 UTC.
TEST and DEV took October as an incremental load. Michael's direct PRD access
ends at the end of November; after that PRD loads go through the
`tracemark.admin` account.

**October** (run `095502`, legacy detection): 89,092 BDT from 47 sources, 2,434
harvest areas, 37 unresolved; promoted and exported. The drop lacked the private
timber mark extract, supplier declarations and shipment advices - asked of
Honey; rerun when they come. Three boom files arrived without a header row and
were given one by hand (originals kept).

**PRD showed nothing, and the cause was in TraceMark's own code.** The deployed
`tracemark-integration-sync` skips any table with no row in
`tracemark_integration.sync_state` (Postgres), which a one-time
`load-tracemark-integration` command creates; it had never been run on PRD.
Found from the sync's logs and source; the fix (three `sync_state` rows, before
the 24-hour first-run lookback expired) passed to James. PRD was populated by
16 November; how the TraceMark team resolved it was not recorded.

**Fellwatch replaces the legacy detection service** (HARP 0.66.0). Config
`sources.detection.service: fellwatch`, `--service legacy` kept for comparison;
the key only in `FELLWATCH_KEY`. October compared: 2,449 detections / 26,906 ha
against legacy's 2,444 / 25,790 ha; 99.8% and 99.4% matched both ways; every
matched date identical; Fellwatch holds all of legacy's polygon ground plus 3%.
Each month records its `detection_run_id`. **Batching unchanged:** Fellwatch
suggested separate polygons per batch at 5-9 MB; deferred, because the current
~2 MB MultiPolygon batches finished in under a second each.

**Earmarked:** a reader for WFP's timber mark → licence list (a HARP reference
table as fallback; SOURCE.xlsx is Harmac's and is not edited); recognising
headerless log files; `tracemark replies` reading the tables PRD actually has.

---

## 2 November 2026 — HARP runs in the cloud; the detection layer traced

**Michael.** HARP 0.65.0 deployed to `ngis-tracemark-eo-dev` as a Cloud Run job
(`harp`), state in `gs://ngis-tracemark-eo-dev-harp/state`, running as
`harp-runner@ngis-tracemark-eo-dev.iam.gserviceaccount.com`. One codebase: the
laptop copy is 0.65.0 too, committed, and runs exactly as before; the cloud
additions (`harp/cloudrun.py`, `cloud/`) are used only in the image. Procedure:
`cloud/README.md`.

- **Proven:** January-September exported in the cloud and compared with the
  laptop's export row for row - sce_base 9,334, production_batch 1,039,
  transaction 12 - identical apart from `created_at`/`created_by`. The lock was
  exercised by accident: a second execution found it held and stopped (exit 75).
- **State migrated** by `setup.ps1 -Step migrate`: robocopy to a holding folder,
  then `gcloud storage rsync`. 351 MB, 4,196 files. Left behind: the outbox
  Archive, "Library Monthly - Pending Validation", `tracemark_v1`, archived lots,
  `_replaced`, old quarantine runs. gcloud's own `--exclude` was abandoned: on
  Windows its patterns do not survive the `.cmd` wrapper (one with spaces was
  silently dropped; one with `|` and `^` crashed it).
- **Rule:** one loader per TraceMark target. The laptop loads; the cloud does not,
  until October has been run both ways and matched.
- **eo-prd:** its setup step (bucket, service account, image store) is run
  ahead of time so James can grant both accounts at once - confirm with
  `gcloud iam service-accounts list --project ngis-tracemark-eo-prd`. No image,
  no job, nothing runs there yet.
- **Asked of James:** for both service accounts, `bigquery.dataEditor` on
  `tracemark_integration` and `bigquery.jobUser` in the Harmac TraceMark project
  each loads (dev → TEST or DEV, his call; prd → PRD), and Earth Engine through
  `eo-sandbox`.

**The detection service, mapped** (read-only, from `eo-sandbox`). Not one
program: a front door (`harmac-api-test`, Cloud Run, Node, Zafer, unchanged
since 26 Aug), a worker (`harmac-geojson-processor`, Cloud Function, Python,
27 Aug) and the table both serve, `eo-sandbox.harmac.harvest_polys`. Nothing in
the project generates that table; it is loaded by hand (James, 16, 20 and
21 October, minutes apart from the same loads into Landing's Ahlstrom copy).
The 21 October load is the rebuild that changed the answers. The service is open
to unauthenticated callers. Detail and next steps:
`Harvest_Detection_Service_Investigation_v0_1.md`. Raised with James
(2 November) with an offer to help move the generation into the cloud.

**TRACES.** Harmac asked (2 November) for TRACES web-service credentials for
Nanaimo Forest Products Ltd, in Sarah's format, Acceptance first; a generic
one-page guide sent with it. Open with Sarah: whether TraceMark also needs the
`WebServiceClientId` the EU API sends with every call.

## 29 October 2026 — 0.64.0 loaded into DEV and TEST; the walkthrough

**Sarah Partridge** (29 October): a reload with the same IDs overrides rather
than duplicates; `eudr_operator` "Nanaimo Forest Products Ltd" is correct.

**Michael.** Loaded the 26 October tables: DEV 9,323 rows, TEST 9,334 (13:32
UTC), after James granted Owner on `ngis-harmac-tms-tst-uswe1`. The TEST ledger
was seeded from DEV's with sce_base cleared. Both processed without duplicates;
suppliers show country and harvest-area counts, chip piles show their areas.
The walkthrough with Harmac ran on TEST the same day and went well.

## 28 October 2026 — TEST is the demo environment; DDS and export gaps raised

**Sarah Partridge** (26-27 October): species added to all five products, which
set EUDR Relevant; Paul reran the recompute so lots show their plot counts in
TEST. The code fix is in DEV only.

**Michael.** The 29 October walkthrough runs on **TEST**. Read-only review of
TEST (28 October): all 12 shipments Pass; 689 lots and 350 inbound batches
Pass with plot counts (HAN-267: 1,573); Suppliers and Chip Piles show 0
harvest areas until the 26 October tables (0.64.0) are loaded.

**Raised with the TraceMark team, open:**
- EUDR Relevant is locked to shipments with an EU origin or destination, so
  none of Harmac's 12 can raise a DDS. Most buyers (e.g. Hansol) sell on to
  the EU: can it be overridden, or what else can buyers be given?
- The Export GeoJSON (tested on HP075231-001/01): ProducerName is "HARP" on
  every area (from `sce_source`; should read `producer_name`); the 3 Mosaic
  points carry Area = 0 (HARP sends none); ProductionPlace gets `_1`, `_2`
  suffixes instead of our names, with no `sce_id`; only the four EUDR fields
  come through. Point harvest areas export as HARP's display circles -
  accepted for now.
- Load the 0.64.0 tables into TEST; whether a reload updates or duplicates.

**Not changed:** HARP sends no inbound transactions by design - deliveries are
supplier-month batches. Monthly delivery volumes per supplier could be added
later. The HARP schema stays as it is.

---

## 27 October 2026 — Product species from Harmac's grade specs; point buffers left to TraceMark

**Sarah Partridge** (Teams, 26 October): the five products are invalid because
species are mandatory; lots show 0 plots because parent batches do not
inherit the plot count from their child batches (hers to fix); the historic
deforestation column removed from Harvest Areas; 13 harvest areas show 0 ha -
should points without an area stay points or take a generic 4 ha buffer?

**Michael.** Species are given per grade as Harmac's own grade specification
ranges by furnish group - REG FB fir 40-100, hembal 0-60, cedar 0-15; M10 FB
0-40/45-100/0-25; M10C FB 0-15/35-75/25-50; K10 FB 0-15/3-50/50-82; K10S FB
0-7/0-18/82-100 - with the species in each group: fir (Douglas-fir, spruce,
lodgepole pine, red alder), hembal (western hemlock, amabilis fir, grand
fir), cedar (western redcedar, yellow-cedar). Ranges, not measured averages:
the spec is Harmac's record, and lot composition varies within it. Group
membership is HARP's reading, to be confirmed with Harmac. EUDR Relevant to
be Yes on all five.

The 13 are Mosaic's producer-declared points with no area. A generic 4 ha
buffer on TraceMark's side is accepted; HARP writes none and states no area.

No HARP change. The 26 October tables (0.64.0) stand; their load is with the
TraceMark team, with the question of update versus duplicate still open.

---

## 26 October 2026 — HARP deploys twice: eo-dev and eo-prd

**James Dingle**, asked where HARP should run: the projects already exist -
`ngis-tracemark-eo-dev` and `ngis-tracemark-eo-prd`, in the `tracemark-eo`
folder, made for anything that feeds TraceMark. Michael added as Owner on
both. He "strongly advised" at least two deployments, not for the TraceMark
targets but so a HARP change is proven before anything can affect the PRD
TraceMark instance.

**Michael.** Agreed. One image, run first in eo-dev (loading Harmac DEV, and
TEST if James wants it direct), then promoted to eo-prd (loading PRD). Each
keeps its own state. October runs locally and in eo-dev side by side, and only
the local result is loaded until they match. Michael does the setup; James
grants dataset access to the service accounts once they exist.

Michael's earlier proposal - one deployment writing to all three - is
superseded.

---

## 26 October 2026 — Export follows the TraceMark team's adjustments

**Paul Merenda** (Teams, 26 October), answering Sarah Partridge's points of
22 October: suppliers as type `Supplier`; country, province and district left
for TraceMark's geo match; linkages from each harvest area to its suppliers
(option a); and `created_at` set when rows are loaded, since ingestion picks
up rows by a recent `created_at`.

**Michael.** HARP's output changes to match from 0.63.0. Nothing is resent:
the DEV data was adjusted by hand on TraceMark's side, and the next load is
October's. James copies DEV to TEST. Regions are blanked in the export only;
the library keeps the regions it resolved. Rows without geometry keep a
country code and a standardised province code.

---

## 21 October 2026 — HARP writes to BigQuery; ingestion is TraceMark's

**Paul Merenda** reviewed the tables ("aligns really well with the TraceMark
ingestion schema"), asked for HARP to write to BigQuery directly, confirmed
harvest areas may be shared between suppliers under `sce_source=HARP`, and
asked for a display circle on point harvest areas. All done the same day;
January-September loaded into Harmac DEV - 9,334 entities, 1,039 batches, 12
shipments.

**Michael.** With the data loaded and accepted in review, ingestion and the
test release are in the TraceMark team's hands. HARP changes in response to
their feedback, not ahead of it.

**Decided without TraceMark's confirmation, as the safe choices** (Paul not
available to ask): a changed entity or batch is sent again under its key; a
changed shipment is held, because a new version restarts its DDS; nothing is
ever deleted; nothing is written without `--go`.

**Roadmap set** (design doc §13): a local October cycle with an incremental
load, hardening for the cloud, deployment to GCP, the intake front end, and
production by 13 November - realistically triggered by hand at first.

## 21 October 2026 — Declared permits are finished at P1a, and reach their deliveries

**Michael.** Every harvest unit under a Washington permit a supplier declares is
kept as a finished harvest area at P1a, not searched at P2a. The supplier named
the permit as the origin of the month's wood and the state gives the boundary:
the same footing as a register block named by a mark on a delivery. All units
under a permit are declared, because the supplier did not say which; a permit
averages 1.7 units. Harvest dates are not needed for this.

**Why.** At P2a only harvest detected inside a unit in the July-September
window was kept. Manke's September named 20 permits over 34 units and detection
kept 8: their permits are largely numbered in 2024 and were cut before the
window opened. Searching discarded declared origin.

**Scope.** Permits a supplier declares - Willis and Manke. Permits HARP finds by
matching a company name in FPARS are not declared by anyone and stay P2a.

**With it.** A detection lying half or more inside a declared permit unit gives
way to the unit, as it already did for a producer's boundary.

## 21 October 2026 — Manke's workbook read by the existing reader

**Michael.** Manke's monthly report arrived as a workbook in the same layout as
the screenshot of 15 October. It is read by `declarations.py`, extended rather
than duplicated: workbooks recognised by contents, owner and unit and volume
carried, every permit in a cell read. The declaring supplier is taken from the
file name and matched to the month's delivering codes, so the file is saved
with the supplier in its name. Rows without a permit - about 15% of September's
volume - are listed with their volume; nothing is asked of Angela yet.

This closes the 15 October entry: the reader was to be built when a standard
file arrived, and one has.

## 21 October 2026 — A legacy GeoJSON fixed only where the customer pointed

**Michael.** Hansol asked, through Honey, for a revision of the August 2025
GeoJSON for order HP074204 (HAN-251): one sliver of 0.42 m² in parcel #91.
The file predates HARP and was made by the previous provider. Only that
fragment was removed; every other byte is unchanged. The file's other problems
- 32 licences placed on two shared buffered points, duplicated and overlapping
parcels, two more degenerate fragments - were reported to Honey and not
corrected, because correcting them would substantially change someone else's
filed work. Whether fixing legacy data is in scope was put to Nathan.

## 20 October 2026 — The TraceMark export follows TraceMark's own schema

**Paul Merenda (Principal Product Engineer, TraceMark).** HARP writes three
tables in the `tracemark_integration` BigQuery dataset - `sce_base`,
`production_batch`, `transaction` - which TraceMark ingests on a schedule.
The schema is fixed, used by 31 instances across 13 clients, and will not
change. A batch is a footprint with no quantity; outbound batches are arrays
of inbound batches. `sce_custom` and `sce_linkages` are vestigial since
TraceMark 2.0. Geometry must not repeat in `sce_base`.

**This supersedes the Drax-shaped export** (9-13 October), including the
supplier ID as the inbound batch (13 October): the inbound batch is now the
supplier-month. Michael: HARP stays local and manual until the TraceMark team
accept its output; deployment follows.

**Decided, as defaults pending Paul's confirmation:**

- inbound batch per supplier-month, matching how library plots link to
  suppliers; a `:P1` subset per supplier-month for reach-back months;
- no delivery transactions; shipments only;
- Harmac's own lots and entities have a blank `supplier_code`/`sce_source`,
  the schema's first-party convention; harvest areas take `sce_source` `HARP`;
- supply sources and chip piles written as entities; the digester dropped
  (meeting of 20 October); baled storage kept;
- an area whose outline changes between months keeps its latest outline,
  verbatim, with the change reported. Merging outlines would alter supplier
  geometry.

**Accepted difference from the lot packages.** A footprint built from shared
inbound batches cannot collapse a detection into a declaration of another
month the way a package does, so 397 of 689 lots carry such detections as
extra entities; area changes by under 1%. Over-statement by representation,
never omission.

## 15 October 2026 — Permit lists: one general reader, built when a standard file arrives

**Manke Lumber's September purchase list**, sent by Angela Hakala as a
screenshot of a spreadsheet. Grouped by landowner, then tract, with a volume
and a Washington Forest Practices permit per tract: `FP# 2424387`, or two in
one cell (`FP# 2424760, 2424761`). 84% of the month's volume carries a permit.
The rest carries a certification number (Hancock/Muckleshoot), contract
numbers only (Weyerhaeuser), federal land (Fort Lewis), or "misc logs from
Washington State DNR sales".

**Nothing is built until a standard file is agreed.** Michael: no ingester
for a format the supplier has not committed to. Harmac asked for the
supplier's own spreadsheet rather than a screenshot, in the same layout each
month; no new layout is asked of them.

**When it arrives, the existing identifiers reader is extended, not
replaced.** `declarations.read_table` already reads Willis's permit list.
Planned changes, all inside it:

- every seven-digit permit in the permit cell is taken; text around it
  (`FP#`) and a second permit in the same cell no longer stop the match;
- `.xlsx` read alongside CSV;
- owner, tract and volume carried through where the columns exist, matched
  by name as now;
- a row with no permit is kept and reported, not resolved. Each declaration
  reports the share of its volume that resolved to a permit.

Resolution (`sources/fpars`, P2a) and detection are unchanged. The same
reader serves Willis, Manke and any later supplier that lists permits.

**The unpermitted 16% is deferred.** It stays on Manke's name-based search.
Permits for the Hancock and Weyerhaeuser tracts, and DNR sale numbers, are
not being asked for now.

## 15 October 2026 — Known: declared plots dated after the lot

DEMO-001 (produced 20-21 August) carried two producer-declared plots whose
stated harvest date is 8 September. Declared plots are read from neighbouring
months and are not checked against the lot's production window. A plot
harvested after a lot was made cannot be in it. Not fixed; to be addressed in
the walkback's plot selection.

## 13 October 2026 — One batch per lot, and a walk with a total order

**Nathan Eaton's second review.** TraceMark will apply the 200% walkback
itself, from the inbound deliveries and each lot's recipe. Michael: implement
what Nathan asks for and hand it back, rather than return with questions.

**One production batch per lot.** The Reclaim transaction is folded into
Production as recipe lines - one per pulp group per run, chip mass at 100%.
Nathan: the Reclaim rows "are really just the formulas to select the
deliveries that go into the production batch".

**The inbound batch is the supplier ID**, and supply sources are static,
keyed by it. **`sce_source` is populated**, Nathan's preference, although the
Drax model allows it blank for a single-supplier deployment.

**The walk is ordered by arrival time, then LOADID.** Found by testing
whether a walk from the tables could reproduce HARP's: it could not, and
neither could HARP reproduce itself - shuffling the delivery file changed a
quarter of lots' supplier sets, because tied loads were taken in file order.
A declaration that depends on the order rows were exported in is not
defensible. Changes which of two equally-timed loads is taken; a determinism
fix rather than a change of method.

**The pulp group, not the pile, matches deliveries to a recipe.** SPF has its
own pile but is fir for the walkback, per the ruling of 21 September; a walk
by pile would miss 766 loads. Carried in `item_code`.

**Resolved by reading the data rather than asking:** whether one order spans
several shipments - every advice is one order and one lot, so the order
number is the shipment's key, and a split order would be a further line.

---

## 9 October 2026 — The 200% cut goes into the tables, and the silo level goes

**Nathan Eaton's review of the first TraceMark table package.** He traced a
purchase order back to a lot, asked for the chain onward to harvest areas,
and in doing so found that the step he calls the magic step was not in the
tables at all.

**The 200% walkback is now written into `sce_linkages`, as `batch_id` and
`batch_supplier_bdt`.** It had lived only in the lot packages. The exported
linkages said which harvest areas sat behind a month's deliveries, which for
one lot is the whole month's intake of its species: 2,340 harvest areas for
NAK-3, a 27 tonne lot. True, and useless as a declaration.

Two added attributes on an existing table rather than a new table. Michael's
constraint and the right one — new attributes are the latitude the Drax model
already takes with `supply_chain_depth` and `precision_tier`, and a new table
needs a schema change nobody has agreed to. An edge with an empty `batch_id`
is still the month-wide entity graph, so what James had already built against
continues to work.

**`batch_supplier_bdt` is the supplier's tonnage, not the plot's**, repeated
on every plot that supplier reached. It cannot be summed across plots. Mass
cannot be attributed to a plot by anything: no record exists anywhere of
which truck carried which block's wood. The column exists so the magnitude is
visible, and is named so it cannot be read as something it is not.

**The chip silo level is removed, and Reclaim runs pile to digester.**
Michael: *"I think we ditch the silos altogether and just go with the piles."*
Nathan had proposed collapsing piles and silos into one storage
classification; dropping the silo is the same reasoning carried further.

The silos are species-segregated hoppers that feed the digesters and are kept
perpetually topped up — Harmac never let one fall below about half — so
movement into a silo is continuous, undocumented, and carries no information a
declaration could rest on. Modelling it meant deriving a Charge transaction
from a Reclaim that was itself derived: a second invented hop between two
invented endpoints, adding a join without adding evidence.

Four transaction types instead of five. **This supersedes the open question in
the 19 August entry below**: there is no silo movement record to wait for,
because there is no silo in the model. Appendix A's silo capacities go unused.
If Harmac ever meter the draw from a silo, the hop comes back — deliberately,
not because somebody assumes its absence was an oversight.

**One digester carries every transaction.** Harmac record which lot was made
but not which of the three vessels made it, so attributing a lot to Digester 2
would be a guess written into a traceability record. A catch-all entity
carries the Reclaim and Production rows; all three real vessels are written as
entities with nothing pointing at them, and `carries_transactions` says which
is which. The plant is described honestly and the attribution can arrive later
without the entity list changing.

**The mill's own plant is static and keyed without a month.** Piles,
digesters, bale storage and discharge destinations get one row for the whole
export instead of a copy per month, so the master list is the entity list —
which is what Nathan asked for. Harvest areas and supply sources keep their
month, because what they are is month-specific: a harvest area is ground
declared in a particular drop.

**Discharge destinations are consignees, resolved once across the corpus.**
The advices name a customer's postal address, not a berth, and that is what is
recorded, verbatim. Six of the eleven readable advices are scans whose Ship To
block OCR reads interleaved with the three columns beside it. The destination
is picked per consignee, preferring a digital advice, grouped on Harmac's own
lot numbering; every raw string is kept and `from_scan` flags the consignees
that could only be read from a photograph.

**Nothing is geocoded.** Michael drew the distinction explicitly: tagging a
fixed site is not the same as altering supplier geometry, so geocoding the
plant would be acceptable in principle — but no coordinate has been supplied
for any of it, and inventing one for a consignee's postal address would put a
point of our making into a traceability record. Requested from Harmac instead.

**Not resolved by inference: the lot sheets' `Warehouse` field.** Three of the
four bale storage rows name what look like destination ports — `ONSAN,
KOREA`, `GUNSAN, KOREA`, `SOUTHAMPTON PORT` — while the `Bay` column beside
them is plainly a physical location at the mill. The fourth is a consignee.
Left exactly as extracted; the question is with Harmac.

**Still to settle with Nathan.** The lot details and shipment advices Harmac
send cover EU-bound lots only. That is sufficient for declarations but means
the plant's full throughput cannot be shown if anyone audits the
apportionment.

---

## 8 October 2026 — A producer's declaration belongs to the month it arrived in

**Michael, on a Mosaic boom declared in September for wood cut in 2025.**
*"Even though it was caught last year, it's still valid in the sense that they
just got the chips now even if it's just been sitting in a yard for a year."*

**A declaration is filed under the month it was handed to us, not the month
its wood was produced.** Harmac sending a boom with a September drop is the
statement that the wood reached the mill then. The old reader keyed off
production dates and silently discarded anything outside the month being run,
which cost 319 declared features across the intake.

Michael rejected the first design — an accumulating store of unconsumed booms
— on the grounds that nothing would re-attach a dumped boom to a consumption
month. He was right: chips arrive under the chipping mill's source id, not the
timber mark, so the delivery record cannot make that join.

Production entirely *after* the month is still skipped. A boom sent in January
whose chips were not produced until April cannot have fed a January lot. The
feature carries both halves — `harp_declared_in` and
`harp_production_months` — because an auditor asking why a 2025 cut sits in a
2026 month needs both.

**The hole threshold is 1.0 hectare.** Michael, after rejecting 0.25 and 0.05:
*"Let's just arbitrarily set it to 1 hectare."* His reasoning, recorded rather
than ours: a hole worth excluding from a declaration is a reserve a person
walked around, and that is a feature of about that size. It also meshes with
`hole_mode: fill_or_split` rather than fighting it.

---

## 21 September 2026 — Every plot linked to the chip deliveries it can enter through

**Michael, after an audit of January found 318 of 720 plots unreachable by any
lot walkback.** A walkback matched plots by the name of who harvested them; for
toll-chipped fibre the delivery's supplier is the chipper, so DCT's walkback
walked past Mosaic's areas and its own log-arrival blocks. And a small mill
sharing a district with a bigger one was only ever a candidate, never named, so
it reached nothing - 15.5% of January's fibre.

**Every plot carries the chip deliveries it can enter through, and the walkback
matches on that.** Most certain first: the boom's sort yard, the register's
routing, the supplier's usual chipper. A detection takes the union of every
area it falls in.

**`CLM`, `CLN` and `JDR` are taken as DCT's sort yards.** Every sort yard the
register names routes to DCT, and the boom locations line up with them.
Michael: "assume they are." Unconfirmed by the client.

**A mark with no route is linked to every toll chipper that delivered that
month.** Michael first suggested `WWW` as a catch-all producer; linking to a log
purchasing code would leave the mark unreachable, since such a code never
appears on a chip delivery, and it would mix these marks with WWW's real
purchases. The every-chipper link keeps it traceable. Michael's standing rule:
no unknowns in final data - a gap gets a reasonable, stated filler.

**The name on a plot is unchanged** - largest by tonnage. Michael considered
random and then tonnage-weighted random attribution; neither affects who can
trace a plot, so the name stays as it was and the list does the work.

---

## 21 September 2026 — Search areas only for suppliers who delivered

**Michael, agreed.** Search areas were built for every supplier in the
reference register, so January carried 144 plots attributed to Green Diamond,
Mercer, Roseburg and PRO, who delivered no chips in 2026. They are now built for
the merchant suppliers in the month's delivery record only.

**Toll chippers get no search area** - their chips are the client's logs, traced
through the pool, and a district round the chipper is a false origin. S&R keeps
one for its own sawmill chips.

---

## 21 September 2026 — One species taxonomy, and the walkback by species

**Michael.** Species is written four ways across the chain - pulp groups on the
lot, scale codes on deliveries and log returns, names in the library. One
crosswalk to the mill's three piles, applied everywhere.

**Michael's rulings on the codes:** SPF to DFIR; cedar is cedar, so yellow-cedar
to RCEDAR; alder to DFIR; whitewood to the fir pile, "not really integrated
directly - their fir is a mix". Anything else defaults to DFIR, where the mill
puts the mix.

**What a tree is and which pile it goes in are kept apart.** Whitewood is hemlock
for its HS code and DFIR for the walkback.

**Species annotates a lot's package, it does not filter it.** Michael agreed:
most species comes from a raster, and a harvest area is a mix, so a species
filter would drop real origins. Each plot is scored against the lot and listed
best first.

---

## 21 September 2026 — Species as scaled at the mill

**Michael: "rebuild them with everything in them that's possible. Don't just
pare it down."** Every log in a scale return carries a species code. A mark's
species is taken from its logs, weighted by volume, ahead of any raster.

**Michael confirmed the group codes** - HB hemlock-balsam, WH whitewood, PI pine.
Unknown codes are left out and reported, never guessed: a wrong genus puts the
wrong HS code on the declaration.

---

## 21 September 2026 — The register's harvest dates are gospel

**Michael: "take the registered dates as gospel wherever possible."** The
register's own disturbance dates come first; a registered block with no date
anywhere is left undated rather than given a neighbour's.

---

## 21 September 2026 — Barges converted from VU at the client's factors

**Michael, on 3.375 BDU per cubic metre: "apply to all species."** Barges record
tonnage as VU with BDT blank - 136,076 BDT, 24% of the fibre from January to
July, counted as nothing until now. One VU is 2.039 cubic metres, from the
client's table; through 3.375 and 1.0886 that is 0.658 BDT per VU for every
species.

The weighed loads imply a density per species - fir 0.907, hemlock 0.839,
cedar 0.658 BDT per VU - so the single factor understates fir and hemlock
barges by about a quarter. Recorded, and used as instructed.

---

## 21 September 2026 — S&R chips the client's own logs

**Michael: "assume those are Harmac's own logs, chipped, coming in."** S&R's yard
receipts were classed as own yard and left unresolved - 11,600 BDT in January.
S&R is now a toll chipper.

**Its pool is the log purchases routed to no other chipper** - Michael chose this
over leaving it unresolved. Four marks in January; which logs go to S&R is the
question that would tighten it.

---

## 21 September 2026 — The log purchase backlog combined by month

**Michael.** Nine months of log purchase files, not uniform, combined into one
`Log_Marks` file per month carrying every field the sources have in common,
filed by each log's own boom arrival. They replace the originals in the intake
folders; future months arrive raw and read the same way.

---

## 21 September 2026 — Not done

**The outage circuit breaker** - built, then withdrawn by Michael: "forget about
the outage fix, it's nothing." An outage costs one timeout per lookup rather
than one per run.

**Private marks straight to the private registry** - let go. They go to the
tenure register first and fall through to the registry correctly unless the
register is down; four were lost that way during one outage.

---

## 11 September 2026 — Detection reaches back two months

**Michael.** A chip delivered in May came from a log cut before May. The window
searched only the declared month, which found harvest that had not been
delivered yet and missed the harvest that fed the month.

A May run now covers 1 March to 31 May. The window ends at the month's end
rather than shifting wholesale, because some of what a month delivers really
was cut within it.

**Two months is a working assumption about turnaround, not a measurement.**
Changeable in config. If a month's detections cluster at the very start of its
window, it is too short.

**The same block appearing in several months is correct.** A block cut in
March feeds March, April and May deliveries. Each copy is tied to the
deliveries that drew it in.

---

## 11 September 2026 — One detection, one feature

**Michael, after seeing a month come back at 14,348 features from 3,254
detections.** A detection falling inside several suppliers' areas was emitted
once per area, and one inside both a registered block and a district was
emitted at both tiers.

**The weaker tier is dropped.** Knowing a harvest sits in a registered block
already places it more tightly than a district can, and keeping both made the
file contradict itself.

**Where several suppliers are candidates, the largest by that month's tonnage
is named and the rest are listed beside it**, with the source field saying in
words that it is a ranking rather than an establishment.

**Keeping one at random was considered and rejected.** Michael's own framing:
it replaces "we do not know which of these four" with "it was this one",
which looks certain and is wrong most of the time. Ranking by tonnage is also
a guess, but a stated one with its reasoning attached.

---

## 11 September 2026 — Log delivery records

**Harmac, on being asked for monthly timber marks.** Some suppliers send a
scale return; others will get a spreadsheet made by hand. Both say which marks
arrived and when.

**A mark on a real arrival names a specific harvest**, so these resolve to a
cut block and are finished. The first file carried nine marks, four of which
were not in the supply register at all.

**Log volume never enters the tonnage.** Those logs are chipped elsewhere and
arrive again as chips; counting both would count the same wood twice. Cubic
metres are carried as stated rather than converted - the factor varies by
species and moisture, and a wrong one is worse than two units.

**The reader looks for the facts rather than the layout**, so a new supplier's
format is a line in a table rather than a new reader.

---

## 11 September 2026 — The monthly input library

**Michael, adopting the layout the cloud deployment specifies.**
`<intake>/YYYY-MM/<submission-id>/`, local or `gs://` with nothing else
changing.

**The submission id is for corrections**, not batching: a month arrives as
-001 and a corrected month as -002, with the original left exactly as it was
processed.

**The library is read across months.** A lot walkback reaches back until the
mass is covered, which can span several months of deliveries.

---

## 9 September 2026 — The month is what arrived, not what could have

**Michael, after seeing the real monthly delivery records.** The pipeline had
been taking its work from the supply source register: a July run resolved 217
identifiers to declare a month in which 41 sources delivered.

**The register is a master list**, not a work list. 159 of its 279 rows are
log purchases that arrive back later as chips under a different source
entirely, and most of it delivers nothing in a given month.

**And the volume split is the fact that matters.** 71% of the fibre is
residual chips bought from a sawmill, which carries no timber mark and never
will. That is a ceiling, not a gap to be chased, and a month counted in
features could not say so. Everything is now reported in bone-dry tonnes.

**Own yard material is no longer resolved.** It arrived, but not from a
forest this month, and declaring it double counted the wood that did.

---

## 9 September 2026 — Toll-chipped receipts resolve to their mark pool

**Found in the register.** A chip receipt from DCT or Mid Island is the
client's own logs coming back, and the register records where each log
purchase was sent - "Direct Delivery MIDISL". That routing is the only link
between a log purchase and the chips that come back from it.

So the pool of blocks routed to a chipper becomes the search area for its
receipts, narrowed by detection.

**P2a, not a new tier.** Michael's own observation: this is the same shape as
pulling a supplier's whole tenure and letting detection say which part moved.
No new mechanism was needed - only a new way of assembling a search area.

---

## 9 September 2026 — Supplier declarations under one roof

**Two suppliers declare their origins and neither does it the same way.** One
exports GeoJSON with the boundary in it; the other prints a table of state
permit numbers and scans it.

Both are the same act, so there is one entry point and the readers sit under
it. A declaration carrying geometry is taken at their word and is finished; a
declaration carrying identifiers is resolved in a public register.

**The scan is read by OCR, and nothing about it has to be trusted.** A permit
that misreads will not resolve; one that resolves is right. Two independent
checks come free: the register validates identifiers, and the printed total
validates volumes.

**Washington permits resolve.** Eighteen of twenty-one on one declaration, to
fifty-four units, every one with an area. That was checked before building on
it, against the actual numbers rather than a sample.

**Which changes what 71% means.** Merchant residual is a ceiling where
suppliers will not or cannot provide - not where nothing exists. One merchant
supplier is voluntarily providing the equivalent of timber marks, and the
large ones should be asked.

---

## 9 September 2026 — Estimating what the services could not answer

**Michael, for a time-sensitive deliverable.** Features the detection service
and the species rasters return nothing for have their values estimated from
the nearest features that do have one. About 7% of a month for dates and under
1% for species.

**On by default and part of the pipeline**, not an option. A deliverable with
blank fields is not a deliverable.

**Nearest by distance, not by supplier.** Two blocks a kilometre apart came
off the same forest whoever bought them; two blocks of one supplier two
hundred kilometres apart did not.

**Above 15% the run says so loudly and the stage goes amber.** Not a rule
about what is acceptable - the point at which somebody should look, because a
month where one feature in six was estimated is one where something upstream
did not answer.

**Every filled feature says so twice**, on `harp_estimated` and in the same
basis field the real values use. Every other feature carries a basis naming
where its value came from; an estimate that looked like an observation would
be the only one that did not, and this is a regulatory deliverable.
`Estimated` is carried into the delivered view so a file containing estimates
can be told from one that does not.

---

## 9 September 2026 — The reference data ships with the package

**Michael.** The supplier register, alias table, mill locations and stated
areas moved from `data/registry` into `harp/reference/`, and a run falls back
to them when nothing else is given.

**Because selecting them is itself a failure mode.** A run without mill
locations builds a circle round a town name for every supplier and says
nothing. A run without the register builds no search areas at all. Both
happened, and neither announced itself.

**A local copy still wins**, so a file somebody is editing keeps being used.
The packaged copy is the floor, not an override.

**And a register that asks for nothing is now flagged.** A report *about* the
suppliers reads perfectly well as a register - right sheet, right columns,
eighty-five rows - and reports that nobody needs a search area. That is either
a finished month or the wrong file, and the run should not have to reach stage
three to find out.

---

## 8 September 2026 — Producer name on every search area

**Found in a run log.** `ProducerName` was omitted on 3,582 of 3,781 features
- 95% of the month. Only the operator-tenure route set it on a search area;
district, county, national forest, stated area and mill buffer all built areas
without one, so every detection inside them inherited a blank.

The delivered EUDR file would have named a producer on 5% of it.

**A search area now names the supplier the client bought from**, with
`harp_producer_source` saying that is what it is - the supplier is not always
the harvester, and a broker names somebody else on the register.

**A bare supplier code is still never used as a name.** That rule came from
`WWW` and it holds here.

---

## 8 September 2026 — Harvest dates are bracketed, and say so

**The client, on behalf of their downstream customers.** Every feature carries
`HarvestStartDate` and `HarvestEndDate`, one month either side of when a
satellite observed the change.

**The field names are what was asked for.** They read as facts and they are
derived, so `harp_harvest_basis` carries the qualification on every feature
and the raw observation stays on `harp_detected_first`.

**A reversed pair is withheld, not swapped.** Swapping asserts an order the
producer did not state; shipping puts an end date before a start date in front
of a regulator.

**And P1a needed its own detection call**, since it resolves without one. The
blocks are buffered, dissolved into a single shape and submitted once.

---

## 8 September 2026 — Species from national rasters, not the provincial one

**Michael, after the client asked for species per harvest area.** Canada's
annual leading-species raster and the US forest type raster, read through
Earth Engine.

**The BC vegetation inventory was tried first and abandoned.** It works, and
where it has attributes it is finer - a surveyed stand boundary with a
percentage per species beats a pixel count. But 48 of 171 harvest polygons
overlapped inventory carrying no species at all: they were detections of
recent harvest, and the inventory had already cleared those polygons because
it knew the ground had been cut. The one thing we want to know is the thing it
blanks.

**The two rasters are not like for like**, and the design document says so.
Canada classifies the leading species per pixel; TreeMap has no species band
and carries the forest type, which is named for its leading species but
classifies the stand. The percentages should not be averaged across the
border.

**Class names come from the assets themselves** wherever they publish them.
Two earlier tables were transcribed from documentation and both were wrong -
one had Douglas-fir as class 1 where the published table has amabilis fir.

---

## 2 September 2026 — Producer-declared harvest areas are taken at their word

**Michael.** A supplier exports their own harvest areas. They go in as **P1d**,
traceability **declared**, with nothing checked against a register.

**Why not checked.** It was tried across 211 files. Of 63 distinct timber
marks, 21 resolved in the BC tenure register and 6% of features produced a good
geometric match - because the two largest suppliers work private fee-simple
land on Vancouver Island, the old E&N Railway grant, which is outside Crown
tenure by definition. Their marks were never going to be there.

Where a mark does resolve the match is exact: 38.01 ha against 38.01 ha,
centroids 1.3 m apart. So the register is kept for one purpose only - finding a
better producer name than a placeholder.

**A fourth traceability value.** Not direct, indirect or inferred. The producer
gave us this boundary and stands behind it, and somebody being accountable is
different from all three.

**Recorded, not rejected.** Points with no boundary, slivers, reversed harvest
dates and placeholder dates are annotated on the feature rather than dropped. A
feature quietly discarded is one nobody can ask about later.

**One that is fixed rather than recorded:** longitude given in 0-360. 119 of
1,450 records place Vancouver Island at 235.5 instead of -124.5. Normalised
before anything touches the geometry, because everything downstream produces
confident nonsense otherwise.

---

## 2 September 2026 — WWW is a log broker

**Angela, answering the question directly.** WWW is WWW Timber Products Ltd.
They buy volume under several timber marks and sell some of the logs to the
client. Coastland Wood Industries does the same.

So the code names a real company - just not one that cuts anything. Sixteen
marks and six unrelated holders is what a broker's purchases look like, not a
data fault.

**It confirms the rule already in place.** `ProducerName` stays as the register
gives it - Cape Mudge, Tsawak-qin and the rest - because they are who cut the
wood, which is what the regulation asks. The broker is the counterparty and
belongs on `harp_supplier`.

That is the caution written into the design document a week earlier: a tenure
holder is who held the tenure, not necessarily who the client paid. Here they
are demonstrably different.

---

## 1 September 2026 — The producer name comes from the register

**Michael, after a supplier code reached a customer.**

Two EUDR provenance files went out carrying `ProducerName: "WWW"`. WWW is a
code in the client's system, and it turned out to name sixteen timber marks
resolving to **six unrelated holders**: Cape Mudge Forestry, Tsawak-qin
Forestry, SSD Sawmill Sales Direct, Cisaa Forestry, the Regional District of
Alberni-Clayoquot, and Boralex. One of those was an airport runway clearing.

**So `ProducerName` is taken from the register, not from the client's code.**
The FTEN `CLIENT_NAME` was already being fetched and discarded; it is now
carried onto every feature at the point of resolution, in EUDR casing, with
`harp_producer_number` and `harp_producer_source` beside it.

**The client's alias is kept.** `harp_supplier` still carries WWW, so a name
that changed can be traced back to the code it came from.

**A bare code is never used as a name.** Where no register named a holder and
the client's own name for the supplier is just the code, the field is left
empty. Visibly empty beats plausibly wrong.

**One caution recorded with it.** A tenure holder is who held the tenure, not
necessarily who the client paid. Wood bought through a broker names the holder
in the register and somebody else on the invoice. `ProducerName` answers the
question the regulation asks and should not be read as the counterparty.

---

## 1 September 2026 — EUDR fields are added, then stripped at delivery

**Michael.** The four regulated fields are added to a month before validation
and the month is stripped to just those four only at the point of delivery.

**Why not strip earlier.** The obvious design - project to four fields, then
validate - breaks lot resolution outright, because a production lot is
resolved against `harp_supplier` and the projection has no such field. That was
built the wrong way round first and caught before it shipped.

**Why it works.** The validator inspects only the four named fields. Both the
blank check and the capitalisation check work from a known list, so `harp_`
fields ride through validation, cleaning and into the library untouched.

**Omit, never blank.** A missing field is Recommended; a field present but
blank is Required. So a feature with nothing known ships its area alone rather
than three empty strings.

---

## 1 September 2026 — Detection is part of a run

**Michael.** `harp run --month YYYY-MM` now goes from the client's drop to a
staged library month in one command.

**Why it changed.** Detection was a second command, and that produced runs
which looked finished and were not. The run log covered only the first four
stages, so a run that never reached detection was indistinguishable on disk
from one that had - which cost an afternoon of looking at the wrong file.

Everything now writes to one log, and the run reports where it stopped.
`detect`, `enrich` and `union` survive as recovery for when the service does
not answer, not as workflow.

---

## 31 August 2026 — A month is approved before it can be declared from

**Michael.** A completed month is validated, cleaned and revalidated, then
staged for a person to approve. Nothing is declared from a month that has not
been.

**Four states, not two.** Working, pending, quarantine, library. Quarantine
exists because early months will contain geometry the cleaner cannot fix, and a
month sitting visibly in quarantine with its findings beside it is more useful
than one that failed quietly.

**`read_month` refuses to read from pending.** A lot resolved against an
unapproved month would look identical to one resolved against an approved
month, and that difference matters.

The intent is a service that promotes clean months itself. Until the cleaning
parameters are settled for this data rather than for supplier submissions, a
person looks first.

---

## 31 August 2026 — No minimum species share in the walkback

**Michael.** A delivery is taken into a lot's walkback if it carries any
species the lot still needs, however small the share.

The case against: a load that is 95% cedar entering a lot that used no cedar,
on the strength of 2% fir, drags a cedar supplier's whole geometry into the
declaration.

**Why it stands anyway.** That 2% is real fibre, and it plausibly came off the
same cut block the cedar did - a stand is rarely one species, and a load
reflects what was standing there. Declining it would refuse to declare ground
the wood may genuinely have come from.

A minimum share was considered and rejected: any threshold would be arbitrary,
and its error runs toward under-declaration.

**Species are still tracked separately.** Each has its own counter and target,
and the walk continues until the slowest is satisfied. What is not filtered by
species is which loads are eligible, not how deep the walk goes.

---

## 28 August 2026 — A search area is never declared

**Michael, on seeing the May output against the detections.**

The rule was that a tenure block overlapping a detection was confirmed and
kept. That is wrong: the block is where a company holds tenure, not where they
cut in the window, so keeping it declares ground that was never touched.

**What is kept is the detection.** The area only says whose it was and what
else is known about it. A detection inside a tenure block takes its mark and
holder; one inside a district takes the supplier and nothing more.

Both are search areas and both work the same way. The tiers record what the
parent could tell us: P2b for a tenure block, P3b for a district.

---

## 28 August 2026 — Titled parcels are search areas too

**Michael.** A parcel was being declared whole, at P1b.

**The measurement that settled it.** Across one month, parcels totalled
**303,434 ha against 71,274 ha of detected harvest** — a median of 41 ha with a
tail to 1,926. Declaring the parcel over-declares by about four times.

A parcel is the ownership boundary; the cut is somewhere inside it. So it is
submitted for detection like any other area — **and its timber mark travels
with it**, so a detection inside inherits a mark that came off the client's own
delivery record.

**That earns its own tier, P1c, rather than folding into P2.** A parcel's mark
is on the delivery: the client bought timber under it, and it was scaled from
that parcel. A tenure block's mark came from querying a company matched by
name, and nothing says the client bought any of it. Same shape of geometry,
different chain of evidence, and folding them would erase the distinction.

**Consequence.** 1,830 parcels moved out of the answer and into the search
set. What is declared for them is now whatever detection finds inside.

---

## 27 August 2026 — Detection is a service, not something we run

**Confirmed by testing against the live API.**

NGIS runs a weekly HLS-DIST job producing a maintained table of harvest
polygons. HARP submits an area and reads what comes back. No Earth Engine
account, no compute, no quota.

**What the return carries:** geometry, a date, an area, a feature type — and no
supplier and no mark. Attribution is recovered by spatial join against the
per-supplier areas that were submitted, which is the reason the union is kept
separate from the geometry it was built from.

**Three things learned the hard way**, each recorded so nobody rediscovers
them:

- **The filename is not to be trusted.** The service names everything
  `.geojson` and often sends CSV. Content is sniffed instead.
- **`sce_id` is a batch id**, one value across every row of a job. It looks
  like a per-feature identifier and is not one.
- **A missing `db-dtypes` package** on the service silently stripped the date
  column from an otherwise successful response. An absent field is not always
  an absent capability.

---

## 26 August 2026 — Union for submission, per-supplier for attribution

**Nathan, confirmed by Michael.** The detection service takes crude, large
bounding areas. Handing it a constellation of small polygons is not what it is
for.

So everything is dissolved into one polygon before submission, and the
per-supplier geometry is kept untouched. The union is a submission artefact and
is never declared.

**Where two suppliers' areas overlap, a detection inside both is attributed to
both.** The geometry repeats and the attribution does not, because a harvest
has to be declarable against whoever supplied the fibre. Accepted as ugly and
correct.

---

## 24 August 2026 — The catchment layer, and its six methods

**Michael, following the three live NGIS deployments.**

Read `tracemark-eo` properly before building — Domtar, Enviva and Billerud all
solve this, differently. The layer follows them rather than inventing a fourth
approach.

- **Domtar** — supplier-declared administrative areas joined to published
  boundaries. Several per supplier, exploded into separate records.
- **Enviva** — mill point, radius held per mill in config, used as a query
  filter against harvest polygons rather than as the declared area.
- **Billerud** — buffer sized by the volume a source produced, not by an
  assumed haul distance.

**Copied directly from Domtar:** a supplier answering *"potentially all
counties"* gets null geometry. An unbounded answer is recorded as no answer
rather than as a large polygon. Nine suppliers currently have no catchment on
that basis.

**A catchment is a search area.** Every feature carries
`harp_plot_claimable: false`. Detection is what turns it into a harvest.

---

## 24 August 2026 — Accuracy over coverage in name matching

**Michael, explicitly.** A supplier-to-tenure-holder match is either verified
or not used. No medium-confidence tier.

The cost is real: eight suppliers who almost certainly hold tenure now have
none recorded, because the match could not be verified from the names. That is
accepted. A wrong holder is thousands of blocks of another company's forest in
a declaration, which is wrong rather than merely broad.

**Unverifiable-but-plausible matches are reported, never used.** `Gorman Group`
against `GORMAN BROS. LUMBER` may well be one firm; the names do not prove it,
so a person decides.

---

## 24 August 2026 — The alias table decides, the matcher proposes

**Michael.** Company-name matches are recorded in a persistent table rather
than re-derived each run.

**Reason.** Part of the answer is not in the names — Teal-Jones Group owns Teal
Cedar Products and no string comparison discovers that. A matcher asked to rule
will reach the same uncertain conclusion every month; a person asked once will
not.

A decision made today holds. Tightening the matcher later cannot silently
change a historical answer, because the answer no longer comes from the
matcher.

**Shared across clients**, not client data.

---

## 19 August 2026 — Supplier catchments

**Decided by Nathan, following his review of the data package.**

Harvest areas for the chip supply base will be produced by detecting harvests
inside a catchment boundary, rather than by tracing individual deliveries.

- **Per supplier, not one shared boundary.** A single catchment covering every
  supplier would span coastal BC, Washington, Alaska, Oregon and California.
- **Spatial and temporal.** A catchment is a boundary *and* a harvest window.
  The same boundary is queried repeatedly with different windows.
- **One batch per supplier per month.** Each batch carries a catchment, a
  window, and the deliveries it covers.

**What this does not change.** 137 sources already have real geometry from the
public register and the private mark route. Catchments apply to the 111 chip
sources only. A catchment is a weaker answer than a resolved cut block and does
not replace one.

---

## 19 August 2026 — Aggregation may be a formula, not a feed

**Nathan.** Rather than waiting on pile and silo movement records, aggregation
can be derived: take a production date, walk back through the logistics table,
and select deliveries until they account for a set multiple of storage capacity.
Worked examples exist from the Drax engagement.

**Blocked on** storage capacity per pile, and confirmation of whether recipes
exist.

**Resolved, 8–9 October 2026.** The 200% approach assumes FIFO, as the EUDR
FAQ does, and Harmac's piles are LIFO — reclaimed from the top, so material at
the base can be old and the exhaustion order gives no reliable basis for a
window. The window is therefore anchored to the **mass of the production lot**
rather than to storage capacity, per the Harmac data model §2.3.1. FAQ 1.17
permits other methods for storage that does not run FIFO, provided material of
unknown origin is not mixed in.

Storage capacity per pile is no longer blocking: it was only needed to anchor
a window to capacity, which is not what we do. Recipes do exist, in the better
form of a measured furnish per lot from daily microscopic fibre counting.

The silo movement feed this entry contemplated waiting for is also moot — see
9 October, where the silo level is removed.

---

## 18 August 2026 — Digital Material Passports ingested, not ignored

**Michael.** The client's own filed declarations are downloaded, exploded, and
sorted into cutblocks and regional areas.

- Cutblocks join the master collection at **P3**
- Regional areas go to the detection pool at **P4**
- Every feature carries `harp_provenance: client_declaration` and **no**
  `harp_source_id`, because none exists
- A declared cutblock with **50% or more** of its area inside one we resolved
  ourselves is **dropped**. Ours carries a timber mark and a tenure holder;
  theirs carries neither

**Why they are not a ladder rung.** A passport has no identifier to key on, so
it runs after the per-source loop rather than inside it.

---

## 18 August 2026 — No preemptive filtering

**Michael, correcting an earlier design.** Every source runs the full resolver
ladder regardless of its class, including chip sources whose identifier names a
mill.

**Reason.** Every code that turned out to matter — the `0R1` suffixes, Mosaic's
apostrophe codes, RYK's five-digit numbers — was judged unpromising by eye and
found to be real when finally tested. The cost of an extra query is trivial; the
cost of a lost cut block is not.

**Superseded** an earlier rule that classified all chip sources as C2 and
skipped them. That rule was inferred from a correlation and stated as a fact.

---

## 17 August 2026 — Retention and the declaration window

**Michael.** Two separate things that were being confused:

- **What we declare** — a rolling window, 24 months by default, applied as a
  query filter. Never everywhere a supplier has ever cut.
- **What we keep** — raw extracts archived as received, never deleted. EUDR
  requires five years of due diligence records, and a roll-off is irreversible
  in a way a filter is not.

**Open.** The right window length is stump-to-digester residence time and only
Harmac knows it. 24 months is a placeholder.

---

## 17 August 2026 — Files recognised by columns, not filenames

**Michael.** A monthly drop is sorted by inspecting each file's columns.

**Reason.** Filenames in this data have been proven wrong three separate ways: a
workbook named "June 2026" whose data sheet is "January 2026" and whose records
were processed in February; a "Calendar Year" label on files that are not
year-to-date; and a `ProcessedOn` field that varies per record rather than per
file.

Registry extracts **accumulate**; a job list **replaces**. A file matching no
signature is reported with the columns it had, never skipped.

---

## 13 August 2026 — Private marks resolve through parcels

**Michael.** BC scaled-timbermark extracts link a private mark to the parcels it
was scaled from, and ParcelMap BC publishes those parcels. That became rung R5b.

**40 of 41 unresolved private sources** are covered, including twelve Mosaic
short codes that nothing had previously explained.

**A parcel is a search area, not an answer.** It is the ownership boundary; a
200 ha parcel behind a 12 ha cut over-declares by sixteen times. Tier P3 until
detection runs inside it.

**`bcparcel` is a dependency, not vendored.** `eudr_geojson` is currently
vendored three times inside `tracemark-eo`, and that is how the Billerud
instance ended up running a stale copy with the profile-filtering bug.

---

## 13 August 2026 — Blanket authority is a structural gap

**Michael, for Harmac to decide.** Nineteen timber marks in the ministry
extracts are blanket authorities — one mark covering an entire class of land,
such as every provincial highway right-of-way or every road held by a
municipality.

These carry real scaled volume, but no plot-level answer exists at any price and
no dataset will produce one. Either the volume is excluded from what Harmac
declares, or the supplier's own harvest records are obtained.

**A compliance decision, not a data problem.** Raised early because it is far
cheaper to settle now than during an audit.

---

## 12 August 2026 — Precision tiers

**Michael.** Every resolved source carries a tier saying how tightly its
geometry is bounded, and a consumer filters on it.

| Tier | Geometry | Plot claim |
|---|---|---|
| P1 | cut block | yes |
| P2 | authority or licence | yes, coarser |
| P2 envelope | holder's tenure in a district | **no** |
| P3 | parcel or constrained catchment | with a stated basis |
| P4 | administrative area | **no** |
| P5 | unresolved | no |

**Reason.** A cut block and a district are both geometry. Treating them as
equivalent is what makes a due diligence statement indefensible.

**Later refinement, 18 Aug.** P2 was covering two different things — a licence
polygon, which is a genuine coarser plot, and a holder's whole tenure in a
district, which is an envelope. The second is now explicitly not claimable.

---

## 12 August 2026 — Registry geometry is never repaired (reversed 19 November)

**Michael.** A polygon from a public register that fails validation goes to
review unmodified rather than through `eudr_clean`.

**Reason.** An FTEN polygon is a government boundary. Nudging a vertex to remove
a sliver means we are no longer asserting the province's polygon but our edit of
it, which weakens the provenance claim that made the geometry worth having.

Supplier-submitted geometry is cleaned; registry geometry is not.

---

## Reversals and corrections

Kept deliberately. A wrong turn that is recorded costs less than one that is
quietly fixed.

| Date | What was wrong | Correction |
|---|---|---|
| 25 Nov | The 13 Nov config note said January-October were built from Fellwatch run `2026-11-10-c` | They were built with the legacy service. Pinning a Fellwatch run would have changed their areas. Corrected in 0.67.3. |
| 25 Nov | A multi-month lot list was read at its first tab | October's 61 lots were January's, loaded to all three targets 13 Nov. Fixed in 0.68.0; the 61 to be deleted by the TraceMark team. |
| 25 Nov | One failing feature cleaned the whole month | Every outline changed and TraceMark would have taken them as new. Only failing features are cleaned (0.68.0). |
| 21 Oct | Units resolved from declared permits reached no delivery | They carried the landowner as supplier and no supplier code, so the link step gave them none and no walkback could reach them. The Willis path had the same gap and was never exercised end to end. Each now carries the declaring supplier's code. |
| 21 Oct | Declared permit units were searched at P2a | Detection kept 8 of Manke's 34. Now finished at P1a (entry above). |
| 21 Oct | The run said every declared area was P1d | "35 will join the harvest areas at P1d" was one producer area and 34 permit units. Counted by tier now. |
| 21 Oct | The monthly clean runs over registry geometry | Contrary to 12 August. `library.cycle` sends the whole month to the cleaner; the protected split in `validate.py` is not used there. **Closed 19 Nov:** cleaning everything is the decision (entry above); the unused exemption is removed. |
| 13 Oct | The walk depended on the delivery file's order | Tied loads taken in file order; shuffling changed a quarter of lots. Ordered by LOADID after time. |
| 13 Oct | 252 barge loads exported with no weight | Recorded in VU. The walkback converted them; the export did not. |
| 13 Oct | Shipments dated by order date | HAN-267 shipped a week before production ended. Ship date first. |
| 13 Oct | Supply-source country truncated from the state | California became "CA". Derived from the state now. |
| 13 Oct | Supply-source geometry written as NaN | Not valid JSON. Null where there is no coordinate. |
| 13 Oct | SPF and cypress mapping in the data model contradicted the 21 September ruling | Appendix B corrected in v0.8; the export follows `harp.pulp_groups`. |
| 9 Oct | The 200% cut was absent from the TraceMark tables | `sce_linkages` gave the month-wide fan-out - 2,340 harvest areas for a 27 t lot - and the cut that makes it a declaration lived only in the lot packages. Found by Nathan asking for a worked example. Now `batch_id` on the linkage. |
| 9 Oct | Chip masses carried the lot's pulp weight | Reclaim rows said a 26.9 t lot of pulp consumed 26.9 t of chips. A kraft mill runs nearer two to one and the ratio differs by species. Understated about 40%. The exporter now imports `chips_required` rather than restating the arithmetic. |
| 9 Oct | `shipment_date` was sliced, not parsed | `str(value)[:10]` is correct for an xlsx month and gives `7/4/2026 1` for a CSV month. Harmac send both. All 3,047 of July's delivery rows carried a malformed value in a NOT NULL field; the advices lost their year. Parsed now, and an unrecognised value returns empty rather than a guess. |
| 9 Oct | `harp lot` crashed without `--provenance` | `advices` was bound only inside the provenance branch and passed unconditionally. The walkback CSV was written, then `UnboundLocalError`, so the walk looked like it had worked and no geometry came out. Found by running the command plainly. |
| 9 Oct | `harp areas --missing --register` raised `NameError` | `mills` is imported in `cmd_mills` and was used in `cmd_areas`. Both this and the entry above are now covered by a test that walks every `cmd_` function's AST and asserts each name it reads is bound. |
| 9 Oct | `LOADID` and `SOURCEID` were present but unfindable | The truck's `LOADID` was written to `production_batch_keys_batch_id`, a field meaning production batch, and `SOURCEID` sat inside the free text of `from_description`. Misfiled is worse than missing: it reads as correct. |
| 9 Oct | Batch linkages rebuilt keys instead of copying the graph's | The walkback knows supplier codes the register does not list, so this invented entities - 17,283 endpoints naming a row absent from `sce_base`. The cut is now a selection from the graph's own edges. |
| 9 Oct | Each run of a multi-run lot emitted its own edges | GLAT-156 is made in two runs, so every plot was written twice - exactly 2x against its package, which reads as a methodology difference and was a missing group-by. |
| 9 Oct | Destinations resolved per month, so one consignee became two | A month holding only the scanned Hansol advice picked its OCR mush; a month with the digital one picked the real address. Resolved once across the whole corpus. The same splitting the master lists exist to stop, reintroduced one layer down. |
| 9 Oct | Three required-field violations reported that were not | Empty `from_sce_source`, `eudr_relevant` and `workflow_code` were flagged as schema breaches. The Drax spec says `sce_source` should be blank in a single-supplier deployment and the others are optional. The one genuinely NOT NULL field in that group, `shipment_date`, was broken and had not been flagged. |
| 8 Oct | A producer's declaration filtered by production month | The reader discarded anything produced outside the month being run, costing 319 declared features across the intake. A boom is evidence of the month it arrived in. |
| 8 Oct | A warning about a register outage crashed instead of warning | `outcome["service_failures"]` was written 340 lines before `outcome` existed. Flagged as out of scope when found, left, and it fired four hours later when the BC tenure register went down mid-run. Fix the one-liner when you find it. |
| 21 Sep | The lot walkback matched plots by the harvester's name, and ignored candidates | 318 of January's 720 plots could not be reached. Every plot now carries the chip deliveries it can enter through, and a detection the union of every area it fell in. |
| 21 Sep | Search areas were built for every supplier in the reference register | 144 January plots for four suppliers who delivered nothing all year. Now only the month's delivering merchants. |
| 21 Sep | `harp lot` demanded a single delivery file before anything else | The intake library added in 0.35 was never reached; every walkback ran through one month. |
| 21 Sep | The desktop window had its own copy of the walkback | It matched by the named supplier only and read one file. It now shares the command's. |
| 21 Sep | The walkback read each delivery for three pulp-group columns the record does not have | Every load was unsplit and lots were satisfied on mass alone. Each load's scale code now goes through a crosswalk. |
| 21 Sep | Barges' tonnage is recorded as VU, and HARP read only BDT | 136,076 BDT, 24% of the fibre, counted as nothing. First estimated at 30% using per-species densities, before the client's single factor was confirmed. |
| 21 Sep | Two months' CSV dates mixed two forms in one column | April lost 1,700 loads and July 900, and the client was told the exports were short. They were complete. |
| 21 Sep | A blank BDT was NaN, and passed the zero check | It turned totals into NaN. The first fix dropped the loads, taking eight real sources out of January; unweighed loads are now kept at no mass. |
| 21 Sep | A log's date came from its boom's creation, not its arrival | One boom created 22 January and arrived 4 March was filed under January. |
| 21 Sep | The raster overwrote every species it covered | A producer's declared species survived only where the raster returned nothing. |
| 21 Sep | The register's harvest dates were fetched and then stripped | 52 of 53 January P1a blocks were given neighbours' dates and the month went over the estimation threshold. |
| 21 Sep | The combined log files were built with only mark, date and volume | Species was dropped. Rebuilt with every common field. |
| 21 Sep | A combined log file matched the supplier register's signature | It replaced the real register for a whole run, and no search areas were built. |
| 21 Sep | De-duplication kept one chipper link where a block came through two | A walkback through the other chipper could not find it. |
| 21 Sep | "Days back" was measured from a lot's start | It came out negative once the walk began from the finish. |
| 21 Sep | A missing import in `harp` | Commands looking for an unshelved month would crash. |
| 11 Sep | The lot walkback started from when a lot began | A lot can run for weeks and fibre arriving partway through went into it. It walks back from the finish now. |
| 11 Sep | The walkback reversed a list that was no longer in date order | One delivery record is in date order; a pool of months is not. Reversing it walked forwards from the oldest, so every lot came back satisfied with an identical delivery count - which is what made it visible. |
| 11 Sep | `describe` gained a fifth return value and one early return kept four | Species failed for a whole month and 79% of it came back estimated. The threshold warning is what caught it. |
| 11 Sep | A species stage exception was caught alongside service failures | A `TypeError` in our code reported as "could not read species", which sounded like Earth Engine. It raises now. |
| 11 Sep | Producer-declared areas had a species list but no dominant | They counted as a blank species name in the month's tally, which read as a raster class that could not be named. |
| 11 Sep | Nothing checked that a delivery record belonged to the month being declared | A folder for one month run with another month's label produced a file named for the second and filled with the first. The run stops now. |
| 11 Sep | `ProductionPlace` named the area rather than the harvest | Two and a half thousand features in one month carried the same string. |
| 11 Sep | The prefetch covered the delivered sources and not the pooled ones | In a chip-heavy month most delivered identifiers are mill town names; the marks that matter are the pooled ones, and 131 were looked up one at a time. |
| 9 Sep | The EUDR lamp was declared and never signalled | It sat grey through every run, reading as a stage that had not happened. |
| 9 Sep | The toll-chipper pool swallowed its failures | Any exception per record was skipped with no count, so a register that stopped answering could take the whole pool and the run would say "0 added" without a reason. |
| 9 Sep | Three constants had two copies each | `BRACKET_DAYS`, `MIN_SHARE`, `POINT_AREA_HA`, and two different implementations of `bracket()`. The point of filling a gap is that an estimated value reads exactly like an observed one; two copies of the number applying it is how that quietly stops being true. |
| 9 Sep | Features dropped from the union in silence | A geometry that cannot be read is a smaller submission, and a smaller submission finds less - which looks like a quiet month rather than a fault. Counted now. |
| 9 Sep | The district lookup could not tell an outage from a missing district | It tries three field names; if all three fail nothing was asked, and returning "no such district" would build a search area on a hole. |
| 9 Sep | A prefetch of the tenure register halved failed batches while retrying each piece with backoff | It turned a short outage into hours of silent waiting. Replaced with a probe, one fallback level, and a retry that does not retry a malformed request. |
| 9 Sep | The tenure register asked one identifier at a time, 663 requests a run, nothing cached | Batched into six, cached for a week. A first attempt at this halved each failed batch while retrying every piece with backoff, which turned a short outage into hours of silent waiting - replaced with one fallback level. |
| 8 Sep | `ProducerName` set on only one of seven search area routes | 95% of a month reached the delivered view unnamed. Every route sets it now. |
| 8 Sep | `harp_jurisdiction` unset on a second `named district` route | Fourteen features a month inherited no country, and the EUDR field fell back to the config default. Found by the guard added when the first instance was fixed. |
| 8 Sep | `is_us` read `harp_jurisdiction` and `ProducerCountry` as one field | They disagree about CA - California in the first, Canada in the second - so a feature with no jurisdiction went to the wrong raster. |
| 8 Sep | A service failure on one source ended the whole run | It died at source 175 of 221 and lost the 174 that had resolved. A source that raises is now recorded as unresolved and the run carries on. |
| 8 Sep | Search areas were built with no jurisdiction | `catchments.py` never set `harp_jurisdiction` on any of its seven routes, and every detection inherits from a search area. The EUDR country field derives from it and a blank falls back to the config default — so Washington and Californian harvest was being declared as Canadian. Found while chasing 24 features that got no species: they were in California and had been sent to the Canadian raster. |
| 1 Sep | `ProducerName` set from the client's supplier code | WWW covered six unrelated holders and reached a customer deliverable. The name comes from the register now, and a bare code is never used. |
| 1 Sep | The EUDR projection built to run before validation | It would have put a four-field collection into the library, and a lot is resolved against `harp_supplier`. Caught before shipping: the fields are added before validation, the stripping happens at delivery. |
| 31 Aug | Tenure blocks classified by a flag rather than by their tier | `harp_is_envelope` is set for R7 only. R6 also produces P2a, so 2,694 of its blocks were filed as harvest areas and would have been declared without detection. The tier decides now. |
| 31 Aug | Tenure blocks classified by a flag rather than by their tier | `harp_is_envelope` is set for R7 only. R6 also resolves by client number and also produces P2a, so 2,694 of its blocks were classified as cut blocks, landed in the harvest file, and would have been declared directly instead of searched. The tier decides now, and a guard reports anything in the harvest file that is not P1a. |
| 28 Aug | A tenure block confirmed by a detection was kept, and the detection discarded | Backwards. The block is where a company holds tenure, not where they cut. The detection is the harvest; the block only says whose it was. |
| 28 Aug | A titled parcel treated as an answer | 303,434 ha of parcel against 71,274 ha of detected harvest. The parcel is the ownership boundary, not the cut. |
| 27 Aug | An empty detection result read as a coverage gap | It was a stale regional copy of the table, and separately a missing package on the service. Two different causes producing the same empty file. |
| 26 Aug | `plot_claimable` asserted a regulatory position | Replaced by `harp_traceability` — direct, indirect, inferred. Whether a tier satisfies a test is a judgement for whoever declares. |
| 24 Aug | A 3,000-block cap per operator, silently truncating | Under-declaration by accident, and invisible — the output read "2,459 blocks" whether or not that was all of them. Cap removed; if one is set, the true total is fetched so the shortfall shows. |
| 24 Aug | Operator tenure filtered by the mill's district | Richmond Plywood holds 270 blocks and none in its mill's district, so the filter returned zero. The district is a flag, not a filter. |
| 24 Aug | `FTEN client tenure` read as geometry already held | The same string means "held" for some suppliers and "outstanding" for others. Reading it as held skipped 21 suppliers and removed 24,806 BDT of catchment. Only genuinely-held systems skip now. |
| 24 Aug | Alta Forest Products treated as a BC supplier | `STATEID` says BC; they mill at Port Angeles and Tacoma. Where the client's record and the mill town disagree, the town is better evidence. |
| 24 Aug | Coos Bay taken as Roseburg's mill | It is a chip export terminal. The chips are made at Coquille, Dillard and Riddle — two counties, not one. Confirmed by search. |
| 24 Aug | Green Diamond placed in one county | They manage ~428,000 acres across Del Norte, Humboldt and Trinity. One county covered about a third. Confirmed by search. |
| 24 Aug | `DISTURBANCE_START_DATE` used to narrow tenure | Cut 3,339 blocks to 15. The field is sparsely populated; filtering on it under-declares. Detection does the narrowing instead. |
| 20 Aug | Only one file in `tracemark-eo` read before advising | Reported that no mill-buffer precedent existed. Enviva does exactly that, in production. Read the repository, not a file. |
| 18 Aug | All chip sources classified C2 and skipped | Product type is a hint about the identifier, not a fact about supply tier. Nothing is filtered in advance. |
| 13 Aug | "Mosaic holds no Crown tenure" | A name-matching failure. The marks sit under TimberWest and Island Timberlands. Never match a tenure holder by the client's name for them. |
| 13 Aug | A transient service failure silently demoted a P1 to a P2 | A miss and an outage are not the same thing. Queries retry, then raise, and the ladder stops rather than falling to a weaker rung. |
| 12 Aug | Shape-based routing skipped the field holding `61/243` | Identify ranks candidate readings; it never eliminates one. |
