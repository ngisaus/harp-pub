![HARP — Harvest Area Resolution Pipeline](data/img/HarpLogo.png)

# HARP — Harvest Area Resolution Pipeline

**Version 0.68.0** · 25 November 2026 · see `VERSION.md` for what changed

HARP aggregates likely harvest areas associated with timber log and wood chip purchases by Harmac Pacific.

Where possible, it resolves purchases using primary government and other authoritative records, including forest tenure, harvest, timber mark, and parcel data.

Where direct resolution is not possible, HARP uses known operating or supply areas and HLS-DIST change detection to identify likely harvest activity within the relevant area and time period.

The resulting geometries are attributed, consolidated, cleaned, and validated for EUDR geolocation requirements.

---

## Outputs

### Monthly

Each run writes to its own folder under `data/outbox`, named for the month and
the run:

    2026-07_run-114328/
      run.log                     everything, in order
      summary.txt                 what came out, and what is outstanding
      1-resolved/                 resolution.csv and the split geometry
      2-detection/                what was submitted, and what came back
      3-month/                    the consolidated month

Runs are kept. They can be removed by hand.

| File | Description |
|---|---|
| `3-month/harvest-YYYY-MM.geojson` | Consolidated harvest geometry for the month, including precision tier, traceability method, and supporting attributes |
| `1-resolved/resolution.csv` | One row per supply source showing how it was resolved |
| `run.log` | Processing log for the run |

### Production lot

| File | Description |
|---|---|
| `lot-<id>.geojson` | Harvest areas that may have contributed fibre to the production lot |
| `lot-walkback-*.csv` | Delivery records included in the lot walkback and the period covered |

---

## Entry points

HARP can be run from the command line using:

    harp <command>

or:

    python -m harp <command>

### Main commands

| Command | Purpose |
|---|---|
| `harp run <drop> --month YYYY-MM` | Process a complete monthly client data package |
| `harp library` | Review staged and approved monthly datasets |
| `harp lot <lot list>` | Resolve production lots back to contributing deliveries and harvest areas |
| `harp areas` | Manage manually supplied operating and search areas |
| `harp supply` | What arrived in a month, and how much of it can be placed |
| `harp species` | Species on an existing month, without running everything else |
| `harp gaps` | Estimate what the services could not answer |
| `harp deliver` | The four EUDR fields and nothing else, for sending out |
| `harp mills` | Manage supplier mill locations and districts |

### Resuming a run

If a run reaches the detection stage but does not receive a result, it can resume without repeating the earlier resolution stages.

| Command | Purpose |
|---|---|
| `harp detect --month YYYY-MM` | Resume at change detection |
| `harp enrich <detections>` | Resume attribution using an existing detection result |
| `harp union` | Build the detection submission polygon without sending it |

### Other commands

`harp summary`, `harp runs`, `harp package`, `harp resolve`, `harp register`,
`harp ften`, `harp forget-parcels`

---

## Desktop interface

Launch with:

    python tools/harp_gui.py

The interface contains four tabs:

**The month**, **Library**, **Lots**, and **Setup**.

The Month tab runs the complete monthly pipeline and reports the status of each stage. If processing stops, the interface identifies where it stopped without requiring the user to inspect the run log.

---

## Investigation tools

The `tools/` directory contains utilities for investigation and troubleshooting outside the normal pipeline.

These include:

- supplier-to-tenure matching: `c2_probe.py`, `ften_candidates.py`, `aliases.py`
- Washington Forest Practices queries: `fpars_*.py`, `fpa_probe.py`
- private timber mark investigation: `ptm_*.py`
- direct detection API testing (legacy service): `dist_api_test.py`
- comparing two detection returns, e.g. legacy against Fellwatch: `compare_detections.py`
- qualifying a monthly drop before it is run: `drop_check.py`
- writing the TraceMark tables from promoted months: `tracemark_export.py`
- sending them to BigQuery, and reading TraceMark's replies: `tracemark_load.py`

### Detection service

Detection comes from Fellwatch, NGIS's harvest detection API, from 0.66.0.
The old `harmac-api-test` service is still there as `legacy`, for comparison.
`sources.detection.service` in the config picks one; `--service` on `harp
run` and `harp detect` overrides it for one run, and the desktop interface
has a picker.

Fellwatch needs a key, read from the environment variable `FELLWATCH_KEY`.
It is never written to code or config. On Windows, once:

    setx FELLWATCH_KEY "<the key>"

then open a new PowerShell window. Every month records the Fellwatch run it
was built from (`detection_run_id`), so its detections can be fetched again
exactly by setting `sources.detection.run_id`.

From Fellwatch run `2026-11-23-a`, blocks under 4 ha come back as polygons
rather than points. **When rerunning a month already loaded into TraceMark,
pin the run it was built from** (January-October 2026: `2026-11-10-c`), or each
small block arrives with a new outline and becomes a second entity.
`sources.detection.small_as` (`shape` or `point`) asks for one form or the
other; blank takes Fellwatch's default.

To compare the two services on a month already run:

    harp detect --month 2026-10 --no-enrich --service fellwatch
    python tools/compare_detections.py <run>\2-detection\returned.geojson data\outbox\detections-<stamp>.geojson

`drop_check.py` answers whether a client's drop is complete, a category at a
time, before anything is run against it:

    python tools/drop_check.py data/intake/monthly/2026-09
    python tools/drop_check.py --root data/intake/monthly --year
    python tools/drop_check.py data/intake/monthly/2026-09 --json sept.json

Green is present and recognised, amber is present but short, red is absent
and needed, grey is absent with nothing to chase. Every verdict comes from
`harp.package`, so a file is judged by the columns it carries rather than its
name. `--json` writes the whole result in the shape an upload screen can
draw, `--files` lists what each file in the drop was taken to be, and
`--year` lays category against month for a whole year at once.

### Writing the TraceMark tables

`tracemark_export.py` writes promoted library months as TraceMark's three
integration tables. It is the last step of the pipeline and the only one
whose output leaves for another system. It writes files; it sends nothing.

    python tools/tracemark_export.py 2026-01..2026-09

Shipment advices are read from the month folders under the intake folder,
where each drop puts them; `--advices <dir>` points elsewhere. A run that
finds none says so loudly: without them there are no shipments, ports or
warehouses, and a load would list all of them as gone.

Give it a range: a lot reaches back two months for log-arrival and declared
plots, and only months inside the export can be reached.

What comes out, newline-delimited JSON shaped exactly as the
`tracemark_integration` tables in BigQuery (`harp/reference/tracemark/`):

    <out>/
        sce_base.jsonl           every entity once - each harvest area once,
                                 whatever months and suppliers it appears under
        production_batch.jsonl   inbound batches, one per supplier-month,
                                 listing harvest areas; outbound batches, one
                                 per lot, listing the inbound batches its
                                 walkback reached
        transaction.jsonl        shipments, one line per advice, naming the lot
        export_report.json       counts, outline changes, short or unreached
                                 lots, anything that did not fit

TraceMark builds a lot's footprint from its inbound batches. A batch carries
no quantity: the 200% walk is HARP's, and its result is what is sent.

Before writing, every row is checked against TraceMark's column definitions
and every key a row names is checked to have a row of its own. A run with a
problem says so and exits non-zero.

A harvest area stored as a point also carries `display_geom`: a circle of its
stated area, for TraceMark's maps. It is never the declared geometry.

Suppliers are written as type `Supplier`. Each harvest area links to every
supplier that delivers it, and to the chip piles those suppliers' loads were
tipped on that month; each supplier links to its piles. On rows with geometry, country, province and
district are left empty for TraceMark to fill by geo match; the library keeps
its own. `created_at` is set by the loader when a row is sent.

The specification is `Harmac_Pacific_TraceMark_Ingestion_Schema_v1_2.md`.

### Sending them to BigQuery

`tracemark_load.py` sends the exporter's output to the `tracemark_integration`
dataset named in the config's `tracemark` section. Only `harmac-dev` has one.

    gcloud auth application-default login          # once, as the .ie account
    python tools/tracemark_load.py load            # the plan; nothing written
    python tools/tracemark_load.py load --go       # writes
    python tools/tracemark_load.py replies         # what TraceMark said

It sends only rows TraceMark has not been given, and remembers what it sent in
`data/tracemark/ledger-<project>-<dataset>.json`. **Keep that file**: it is the
only record of what is in the target, and without it a second load stops
rather than send everything again.

| | |
|---|---|
| new row | written |
| changed entity or batch | written again under the same key - an update |
| changed shipment | held and listed. A new version restarts its DDS, so it goes only with `--resend-changed-shipments` |
| row gone from the export | listed, never deleted |
| unchanged row | not written |

Nothing is written without `--go`; every row is checked against the schema
and every geometry for validity first; tables go entities, batches, shipments,
each as one load job applied whole or not at all, and a failure stops the run
with the ledger reflecting exactly what succeeded. An empty ledger against a
target that already holds rows is a stop.

`replies` reads `production_batch_reply`, `transaction_reply`,
`sce_assessment_status` and `data_ingestion_reply` from where it last left
off, writes each to CSV under `data/tracemark/replies/`, and counts them by
status. Needs the `gcp` extra (`google-cloud-bigquery`).

---

## Monthly workflow

A typical monthly run is:

    harp run ./data/intake/monthly/2026-07/2026-07-001 --month 2026-07

The steps below are in the order a run takes them.

### 1. Sort

Incoming files are identified by their column structure rather than their
filenames, which have proven inconsistent.

### 2. What arrived

The month's work comes from the chip delivery record, not the supply register.
The register lists everything the client might buy from; most of it did not
deliver this month.

Each delivered source is sorted by kind: a sawmill's residual chips, the
client's own logs chipped under toll, their own tenure, or their own material
moving. January to July 2026 was 64% residual chips, 35% toll chipped and 1%
own yard. Residual chips carry no timber mark and are bounded by a search
area; toll-chipped chips are traced through the pool of marks the register
routes to the chipper.

**Barges** record their tonnage as VU rather than BDT, and are converted
through the client's factors - 0.658 BDT per VU. They are about a quarter of
the fibre.

The delivery record must belong to the month being declared, or the run stops.
`harp supply` reports all of this without making a query.

### 3. Log arrivals

Which timber marks arrived, when, where and as what species - from the log
scale returns, the client's load exports, or a combined monthly `Log_Marks`
file. A mark on a real arrival names a specific harvest, so it resolves to a
cut block and is finished.

Each log is dated by its boom's arrival rather than its creation, and takes its
species as scaled at the mill. Log volume never enters the month's tonnage:
those logs arrive again later as chips.

### 4. Resolve

Each identifier is passed through an ordered series of resolution methods,
and the first that produces usable geometry is kept: a timber mark to its cut
block, a private mark to the titled parcel it was scaled from, a supplier to
its forest tenure, a Washington supplier to its Forest Practices applications.

### 5. Search areas

Merchant suppliers who delivered this month, and cannot be resolved directly,
get the most specific search area available: their own operating area, a
natural resource district, a county or a national forest. Suppliers who did not
deliver get none, and neither do toll chippers, whose fibre is traced through
the pool.

### 6. Supplier declarations

A supplier telling us where their wood came from, whatever shape it arrives in.
A producer's own exported harvest areas are taken at their word, with their
own species and dates. A table of Washington permit numbers - a scan read by
OCR, a CSV, or a monthly workbook like Manke's with `FP# 2424760, 2424761` in a
notes cell - is resolved in the public register.

Every unit under a declared permit is a finished harvest area at P1a, the same
footing as a register block named by a mark on a delivery: the supplier named
the permit and the state gives the boundary. They are not searched, and a
detection on the same ground gives way to them.

Each resolved unit is joined to the supplier whose file it is, so it reaches
that supplier's deliveries. The supplier is read from the file name, matched
against the codes that delivered in the month: name the file so it contains the
supplier's code (`September_2026_Report_Manke.xlsx` is `MANKE`'s). Entries with
volume but no permit number - a third-party owner, a federal sale - are listed
in the run log with their volume.

### 7. Link each plot to its chip deliveries

Every plot is given the chip deliveries it can enter the mill through - its own
supplier for a search area, the chipper for a toll pool block or a log-arrival
block. This is what a lot's walkback matches on. A mark with no route to any
chipper is linked to every toll chipper that delivered, so it stays traceable.

### 8. Split, and what is ready

Geometry is separated into finished harvest areas, registered areas to search,
and broader search areas. The run then reports everything by category - what
is finished, what will be searched, what did not resolve - before anything is
submitted.

### 9. Detect

Everything to be searched is combined and sent to the NGIS change-detection
service, for the month and the two months before it: a chip delivered in May
came from a log cut before May. `lag_months` in config.

### 10. Attribute

Detections are joined back to the areas they fell inside. Each appears once,
at the strongest tier that contained it. Where several suppliers' areas
contain it, the largest by that month's tonnage is named and the rest listed as
candidates - and every one of them can reach it in a lot's walkback.

### 11. Harvest dates

The register's own record of the cut first, then a producer's stated dates,
then the detection's date bracketed a month either side, then a second
detection call for blocks still undated. `harp_harvest_basis` says which.

### 12. Species

As scaled at the mill for a mark that arrived; as stated by the producer for a
declared area; otherwise from Canada's leading-species raster or the US forest
type raster. A stated or scaled species is never overwritten by a raster.

### 13. Gaps

What the services left unanswered is estimated from the nearest detected
features, and marked `harp_estimated`. A block resolved from the register is
never given an estimated date. Above 15% of a month the run says so loudly.

### 14. Pulp groups

Every plot's species is rolled up into the mill's three pulp groups - DFIR,
HEMBAL, RCEDAR - which is how a production lot is measured.

### 15. EUDR fields

`ProducerName`, `ProducerCountry`, `ProductionPlace` and `Area`, added alongside
everything else. A field that cannot be filled is omitted rather than left
blank.

### 16. Validate and stage

The month is checked against the EUDR geometry rules, cleaned, and staged as
pending. It enters the library only when approved.

---

## Precision tiers

Each feature carries a precision tier describing how closely the source has been resolved to an actual harvest location.

| Tier | Description | Traceability |
|---|---|---|
| P1a | Harvest block identified directly from a public forest record | direct |
| P1b | Titled parcel associated with a timber mark from the client's delivery record | direct |
| P1c | Harvest detected within that parcel | direct |
| P1d | Harvest area supplied directly by the producer | declared |
| P2a | Registered harvest or tenure area associated with a supplier | indirect |
| P2b | Harvest detected within that registered area | indirect |
| P3a | Broader search area such as an operating area, district, county, or national forest | inferred |
| P3b | Harvest detected within that broader area and attributed to the supplier | inferred |
| P4 | No usable geometry resolved | — |

P4 covers two situations that produce the same result for different reasons. A
source may be unresolved because no geographic basis could be established, in
which case it is a question for the client. Or it may be out of scope, such as
the mill's own yard piles or landfill, in which case no geometry is expected.
Both are reported, and only the first is outstanding work.

### P1

P1 represents geometry tied directly to information contained in the client's supply records.

P1a requires no further detection because the harvest block itself has already been identified.

P1b represents a parcel associated directly with a timber mark. The parcel is treated as a bounded search area rather than as the harvest itself.

P1c is the harvest detected within that parcel.

P1d is a boundary the producer supplied themselves, in their own file. It is
taken at their word: they are asserting they harvested here, and that assertion
is the evidence. Nothing about it is checked against a register.

Not for lack of trying. Across one batch of 211 supplier files, only a third of
the timber marks appeared in the BC tenure register at all — because the largest
suppliers work private fee-simple land that sits outside Crown tenure by
definition. Where a mark does resolve the geometry matches almost exactly, so
the register is retained for one purpose: finding a producer name better than a
placeholder.

### P2

P2 represents supplier-level geometry derived from external records.

For example, a company may be matched to forest tenure or a registered harvest application. This establishes an area associated with that supplier but does not by itself demonstrate that a particular Harmac delivery originated there.

### P3

P3 is used where more precise resolution is not possible.

A broader known operating or supply area is used as the search boundary, and detected harvest within that boundary becomes the resulting harvest geometry.

### Traceability

| | |
|---|---|
| direct | reached from an identifier on the delivery |
| declared | the producer supplied the boundary and stands behind it |
| indirect | reached through the company rather than the delivery |
| inferred | an area, or a detection within one |

Traceability describes how geometry was associated with the supply source.

It does not by itself determine whether a feature satisfies a regulatory
due-diligence requirement.

The two are recorded separately because they can disagree. The tier describes
the geometry; traceability describes the route taken to it. A harvest block
retrieved from a public forest register carries a P1a geometry, but where it
was reached through a tenure holder rather than through an identifier on the
delivery, its traceability is recorded as indirect.

---

## Scanned documents

Scanned shipment advices are read by OCR. That needs two programs outside
Python, on the PATH:

- **Tesseract** - on Windows, the UB Mannheim installer
  (`winget install UB-Mannheim.TesseractOCR`)
- **Poppler** - on Windows, `conda install -c conda-forge poppler`

Without them a scan's customer mark and address are taken as the scanner
read them, which is often wrong; HARP says so in the log.

---

## Production lot walkback

Production lots are processed using:

    harp lot ./data/intake/monthly/2026-07/2026-07-001

or from the **Lots** tab of the desktop window. Both run the same walkback.

Harmac production lots are made from wood chips accumulated from multiple deliveries and mixed in storage before entering production.

There is therefore no direct record identifying exactly which individual deliveries contributed to a particular lot.

HARP addresses this using a historical walkback.

For each production lot, the system:

1. reads the lot weight and its split across the three pulp groups;
2. converts the production quantity to an estimated required mass of wood chips;
3. applies the configured safety margin - currently 2×;
4. walks backward from the moment the lot finished, taking only loads whose
   pulp group the lot still needs, until each group is covered; and
5. pulls every plot that could have entered through a delivery in that window.

A load's species comes from its scale code, through the pulp group crosswalk.
Barges count through their VU. The walk reads the monthly input library, as
many months back as each lot needs; name a single delivery file with
`--deliveries` to restrict it.

A plot is matched on the chip deliveries it can enter through - so a lot fed by
DCT reaches the pool blocks and log-arrival blocks behind DCT's chips, and a
small mill sharing a district with a bigger one reaches every plot in it.
Log-arrival and declared plots are also read from the two months before, since
logs are chipped after they arrive.

Each plot is scored 0 to 100 on how closely its species matches the lot's, and
the package lists the best matches first. Nothing is dropped for its species.

A lot the deliveries cannot cover produces nothing.

This accounts for uncertainty introduced by chip storage and reclaim, including material that may remain in storage for an extended period before entering production.

Conversion factors are configured under:

    sources.lots

HARP also reports the relationship between incoming chip mass and pulp production as a basic QA check.

For a kraft mill, the expected relationship should generally be near 2:1. Results substantially outside approximately 1.5:1 to 3:1 indicate that the underlying conversion factors or assumptions should be reviewed.

---

## Dependencies

HARP uses existing NGIS services and supporting libraries where those functions already exist.

| Dependency | Purpose |
|---|---|
| **TraceMark** | The compliance platform HARP's output is loaded into. HARP produces the geolocation half; risk assessment and due-diligence reporting happen there |
| **TraceMark EO** | HLS-DIST-derived harvest change detection |
| **eudr_geojson** | Validation against EUDR geometry requirements |
| **eudr_clean** | Cleaning and repair of geometry that fails validation |
| **bcparcel** | Resolution of private BC timber marks to associated titled parcels |

Public data sources used by HARP include:

- BC Forest Tenure
- BC Harvest Billing
- ParcelMap BC
- BC Natural Resource Districts
- Washington DNR Forest Practices
- US Census county boundaries
- USDA Forest Service boundaries

---

## When a register is unavailable

The tenure register is published twice - an ArcGIS REST service and a WFS
endpoint on a different host - and they return identical records. REST is
tried first; WFS is tried when REST fails outright.

Lookups are cached between runs, a week for a hit and two days for a miss, so
a run that gets partway before something stops answering keeps what it got and
a re-run asks only for the rest. A service error is never cached: that would
make an outage permanent.

**An outage never reads as "no such record".** That distinction is the one
that matters - a blip on the first rung once demoted a cut block to a district
envelope, which is a wrong answer wearing the shape of a right one.

## The monthly input library

    <intake>/YYYY-MM/<submission-id>/

`paths.intake` in config - a local path or a `gs://` one, with nothing else
changing.

**The submission id is for corrections.** A month arrives as `-001`, and a
corrected month arrives as `-002` with the original left exactly as it was
processed. The latest is used unless `--submission` names one.

A lot walkback reads across months from here: reaching back until the mass is
covered can span several months of deliveries.

## Reference data

Five files ship inside the package and are used unless something else is
given. They are ours rather than the client's, and needing to select them is
itself a failure mode: a run without mill locations builds a circle round a
town name for every supplier and says nothing.

| | |
|---|---|
| `supplier_register.csv` | who has what, and who still needs a search area |
| `supplier_aliases.csv` | supplier to tenure client number |
| `supplier_locations.csv` | mill location and district per supplier |
| `supplier_areas.csv` | operating areas stated by hand |
| `species_groups.csv` | scale code, genus or name to the mill's pulp group |

**`species_groups.csv` should be committed with the code.** It is methodology,
not client data, but the repository's `*.csv` rule excludes it. Add this line to
`.gitignore`, after `*.csv`:

    !harp/reference/species_groups.csv

Two settings in config sit alongside these: `sources.supply.toll_chippers`, the
chippers whose receipts are the client's own logs, and
`sources.supply.chipper_yards`, the sort yards that feed each chipper.

A copy in `data/registry` is preferred over the packaged one, so a file being
edited locally keeps being used. `sources.reference.path` overrides both.

A run lists all five and their row counts before resolving anything.

## Installation

Install HARP and its supporting local packages in editable mode:

    pip install -e .
    pip install -e ../bcparcel
    pip install -e ../eudr_geojson
    pip install -e ../eudr_clean

Editable installs are used because the packages are under active development.

The EUDR libraries are imported only when required during processing.

`shapely` and `pyproj` are required for geodesic area calculations and geometric deduplication.

If a required dependency is unavailable, HARP reports the missing functionality rather than silently substituting another method.

Dependency status can also be checked from the **Setup** tab of the desktop interface.

---

## Repository layout

    harp/
      run.py            monthly pipeline
      router.py         source resolution
      catchments.py     operating and search areas
      detect.py         detection submission and attribution
      detection_api.py  detection service interface
      library.py        monthly library and approval workflow
      lots.py           production lot walkback
      sources/          source and register integrations
      configs/          client and environment configuration

    tools/              desktop interface and investigation utilities
    docs/               design and decision documentation
    data/               regenerated working data

The HARP geometry library is stored outside the repository.

Its location is configured under:

    sources.library.path

---

## Processing rules

### Do not create unsupported geometry

HARP only creates geometry where a reasonable geographic basis exists.

If no appropriate geometry can be established from the available information, the source is recorded as unresolved rather than assigned an arbitrary location.

### Do not declare a search area

A search area is a place to look, not an answer. Where a source resolves only
to a parcel, a tenure holding or an operating area, that geometry is submitted
for detection and is never itself declared.

What is declared is the harvest detection found inside it, carrying whatever
the search area could establish about it — a timber mark, a tenure holder, or
the supplier alone.

A supplier whose search area contained no detection in the period therefore
contributes no declared geometry for that month. This is the intended result:
nothing places a harvest there within the window being reported.

### Require approval

A monthly dataset is not promoted to the HARP library until it has been reviewed and approved.

Completed runs enter:

    pending

Months containing unresolved validation findings are quarantined instead, in
their own location outside the library:

    <quarantine>/2026-05_run-120114/
      harvest-2026-05-QUARANTINED.geojson
      findings-blocking.json
      what-went-wrong.txt

The library is an archive of finished months and nothing in it should need
qualifying. A month that failed validation is a work item, and it is named for
its state so that a file moved out of context still explains itself.

---

## Documentation

`docs/HARP_Design_v1_9_0.md`

Detailed description of the pipeline, resolution methods, precision tiers, and processing workflow.

`docs/Harmac_Pacific_Decisions_Log_v1_16.md`

Record of significant design decisions, including the date, rationale, and any later reversals.

`VERSION.md`

Package change history.

Document version numbers are maintained independently from the HARP package version.

---

## Licence

Proprietary. NGIS internal use only.

Contains information licensed under the Open Government Licence — British Columbia.

County boundaries are sourced from the US Census Bureau.

Forest boundaries are sourced from the USDA Forest Service.

Forest Practices data is sourced from the Washington State Department of Natural Resources.
