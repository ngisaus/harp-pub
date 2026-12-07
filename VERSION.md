# HARP — changelog

The version lives in `pyproject.toml` and `harp/__init__.py`. This file records
what changed and why; it does not assert a version of its own, because a third
place to update is a third place to forget.

Documents version separately. `docs/HARP_Design_v1_9_0.md` and
`docs/Harmac_Pacific_Decisions_Log_v1_19.md` carry their own numbers and are not expected
to match the package.

---

## 0.72.0 — Late files wait for an admin, and every timber mark extract counts

- **Private timber mark extracts are kept in a registry and every run reads
  all of them.** Harmac's extracts are snapshots, not cumulative, and a run
  read only its own month's drop. Each extract that arrives is copied into
  `data/registry/private_marks` (the config's `extracts_dir`, which now points
  there), skipping any whose content is already in it and never replacing a
  file. Each run also sweeps the whole intake for extracts sent for other
  months; what each workbook turned out to be is kept in `_seen.json` so it
  is looked at once. `--private-marks DIR` still wins.
- **Lot ids with a space can be packaged.** "ALB-19 B", "COAST-398 A": the
  portal said "not a lot id". Typed lot ids now split on commas only. The
  cloud's package step finds a lot's folder whatever its case (a shipment's
  lot is read upper case; SAMW-34 and Samw-34 are two lots).
- **Files sent for a month that already has files are held for an admin**
  (Michael, 2 Dec). They go in as the next `YYYY-MM-00N` but nothing runs.
  The client sees: thanks, these need review by NGIS, please stand by. The
  console shows a red banner on every page and a card on the Overview that
  sorts the files by what they need: shipment advice or lot details,
  rebuild the package (no rerun); lot list, re-export (no rerun); supply list,
  deliveries, log deliveries, declarations or extracts, decide on a rerun.
  Buttons: open the month, run the month on every file sent, packages, and
  Dealt with (with a note). Recorded in `portal/flags/<month>/<sub>.json` and
  the activity log.
- **`pipeline <month> all`** runs a month on every file sent for it (loose
  files first, then each send in order; a later file of the same name wins),
  pinned to the Fellwatch run the shelved month was made on. The merged
  folder is `_merged/`, outside the state. Offered on a month's console page
  as "every file sent".
- **`harp run --detection-run ID`** pins Fellwatch to one layer build.
- **`sources.detection.legacy_until: 2026-10`**: a run or detect for a month
  up to then uses the legacy service unless `--service` says otherwise.
  Fellwatch from November.
- **Packages for a month with a late send no longer fail**: the lot list is
  taken from the newest submission that has a spreadsheet, not the newest.
- **A lot whose walkback is short of 200% says so in its package**:
  `walkback.coversPercentOfLot` is what it reached, beside
  `targetPercentOfLot`, with `short` and `shortBySpeciesBDT`. The export
  still writes the lot and lists each short one by name.
- `countryOfOrigin` names every country the walkback reached, largest share
  first ("CA, US"); it used to name only the largest.
- Times on the pages are Vancouver time (`tzdata` added to the web extras).
- Header logos 12% larger. The lot package tables sort by any column.
- `tools/intake_tidy.py` moves a month's loose files into `YYYY-MM-001`
  where the month has no submission folders (October 2026); a month with
  both is reported and left. Plans unless `--go`.
- **Ready for PRD.** `harmac-tm-prd.yaml` has a `cloud:` section (TraceMark
  PRD's sign-in, PRD the only load target) and `tfvars/prd.*` exist. The
  portal's sign-in takes any provider TraceMark has enabled: `microsoft.com`,
  `google.com`, or an `oidc.*` / `saml.*` id named by `provider_labels`, and
  an Identity Platform tenant (`auth_tenant`) if the project uses them.
  `deploy.ps1` runs `terraform init -reconfigure`, so pointing the folder at
  another project's state never offers to copy one into the other.
- `cloud/setup.ps1 -Step migrate -Skip "a,b,c"`: run folders (left out of
  `data\outbox`) and months (left out of `harp-library\pending`) not to copy
  up. Used for PRD to leave the superseded runs and unapproved pendings behind.
- **Deployed to TraceMark PRD on 7 Dec** (`docs/HARP_Cloud_Deployment_Handover_v0_3.md`).
- Not done: emails from the portal. They need a sending account and its
  credentials; the console flag is the admin's notice for now.

---

## 0.71.2 — Where a month has got to, in the portal

- **Each month shows its journey: Sent → Processed → Approved → In
  TraceMark**, with dates and who, on the upload page's "Sent" card and at
  the top of a month's Input data page. Green done, amber under way or
  waiting, red held or stopped.
- **Input data lists where each month stands** in one phrase: "Processing",
  "Waiting for approval", "Held for review", "Approved, waiting to load",
  "In TraceMark (DEV, TEST)".
- Read from what HARP already keeps: the commit, the run, the library and
  the TraceMark load ledgers (a month is in a target when its batches have
  been sent there). The ledgers are read once per change and the result kept
  in `portal/tracemark_months.json`.
- The library's approval time is now passed to the pages.

---

## 0.71.1 — Drafts that say they are drafts, and a deploy that signs itself in

- **The upload page says the files are a saved draft.** A "Draft, saved"
  label, and a line saying the files are kept until commit, that anyone
  with access sees the same draft, and that they can leave and come back.
  An empty draft says files are saved as soon as they are added.
- **Who added each file, and when**, under the file's name
  (`portal/drafts/<month>/meta.json`, kept with the draft and cleared with
  it).
- **Clear draft** removes every file of a month's draft after a
  confirmation, in the portal and the console. Nothing already sent is
  touched. Recorded in the activity log.
- **Another month's unfinished draft is pointed out** on the upload page,
  with its file count and who last added to it.
- **deploy.ps1 checks both Google sign-ins first** (gcloud's, for the image
  build, and the application-default one Terraform uses). An expired one
  opens the browser to sign in again instead of failing at the build.

---

## 0.71.0 — Input data, a month's check after sending, and a review pass

- **"Months" in the portal is now "Input data".** The page lists every month
  sent: when, by whom, how many drops, how many files, and the check it had.
  `/months` still works and goes to `/input`.
- **A month opens to its files and their check.** `/input/<month>` shows the
  files of one drop (a picker when there were several) and the same
  readiness check the upload page shows, worked out on the files as sent and
  kept in `portal/checks/` so it is read rather than redone. The words fit
  the past ("Everything expected was there", "Sent with warnings", "Sent
  incomplete"), and nothing on it can be committed. A month sent before the
  portal is checked too. The console's month page has the same panel.
- **The portal no longer says "HARP is processing" when the run did not
  start.** The files are in either way; it now says NGIS will start it.
- **pack_source 2.7** carries `deploy/`, and only the newest version of each
  versioned document in `docs/` (older ones, and the HPA1_ forerunners of
  renamed documents, are history). pytest looks only in `tests/`.
- **Review pass:** unused imports and variables removed (cli, detect, run,
  catchments, mills, provenance, producer_geodata, web); two loops in the CLI
  no longer shadow the `drop` module's name; the headers of `harmac-tst` and
  `harmac-tm-prd` say they are load targets, not "local development"; the
  config module's docstring describes the Cloud Run job rather than Cloud
  Functions. No change to what the pipeline produces.
- `harmac-dev.yaml`'s PRD identity carries Harmac's Entra tenant id.

---

## 0.70.9 — Maps, Discard, and a portal ready for PRD sign-in

- **Maps have a basemap again, satellite first.** OpenStreetMap's servers
  refused every tile ("Access blocked"): the pages send no referrer to other
  sites, which those servers require, and they are not meant for business
  use anyway. The console's maps now offer Satellite (Esri World Imagery,
  default), Topographic and Streets (CARTO), each asking for the origin to
  be sent. Outlines are drawn in colours that read on imagery.
- **Discard** for a month waiting for approval or in quarantine, on the
  console's Library page. Never a month on the shelf. Refused while a run
  holds the state; recorded in the activity log; recoverable from the
  bucket's old versions.
- **The portal's sign-in project is one config line.** `cloud.portal.identity`
  chooses from `identities` (dev, prd); `HARP_PORTAL_IDENTITY` overrides it.
  `harmac-dev.yaml` carries both: DEV (Google, email) as now, and PRD
  (Microsoft first, then Google; `microsoft_tenant` to fill in).

---

## 0.70.8 — The shipments list, against the real intake

The first look at the real 16 shipments (30 Nov):

- **Customer is the consignee.** The advice's "Customer" is the mill's
  selling company - Coastal Pulp & Paper on nearly every sheet. Who the
  pulp went to is the first line of the ship-to (Hansol, Hankuk, Samwha,
  Glatfelter, Thilmany). The seller is kept as `seller`.
- **"Made before the cloud"** for packages made on the laptop. They showed
  the date they were copied up (today), not when they were made.
- **Made in: the latest month no later than the shipment.** HAN-266 shipped
  on 18 August and showed as made in September, because September's lot
  list names it too and the latest month won (`made_in`).

---

## 0.70.7 — Packages lead with shipments

A provenance package is wanted for a shipment, and the shipment advice is
the only document that says a lot left the mill. The packages page listed
a month's production lots instead - September's 67, of which 3 shipped -
and a shipped lot's own month had to be known to find it (Michael, 30 Nov).

- **Shipments first**, in the portal and the console: every shipment advice
  in the intake, newest first, with lot, ship date, customer, vessel,
  destination, the month the lot was made, and its package - downloadable,
  or **new** (highlighted) if none has been made. Tick and Make packages.
- Read across every month (a lot made in July can ship in August, its
  advice filed in September), once, and kept until an advice changes
  (`portal/shipments.json`). Scanned advices are read by OCR; the laptop's
  `.ocr.txt` beside a file is used where there is one.
- Each package is made from the month whose lot list names the lot, one
  request per month. A lot no lot list names is refused with the way round.
- **Packages made on the laptop count as made** and download from the page
  (October's four).
- **Lots without a shipment** stay available, folded away, for the odd case.
- **One row per lot**: a lot list has a row per production run, so a lot
  made over four days was listed four times (ALB-18). Now one line, with
  its total ADt and its dates.

The first open reads every advice and lot list, which can take a minute;
after that it is immediate.

`tests/test_web.py`: 4 more tests.

---

## 0.70.6 — Sign-in renews itself; Fellwatch gets whole-month requests

- **An expired portal sign-in renews without a click.** The portal keeps a
  Firebase ID token, which lasts an hour; a tab left longer said "No access:
  sign-in did not verify: Token expired" (30 Nov). A sign-in that does not
  verify now goes to /signin, which renews it from the browser's Firebase
  session and returns to the page. Someone signed in but not on the list
  still sees "No access". `auth.Unverified` tells the two apart.
- **Fellwatch's own batch size.** HARP sent Fellwatch 2 MB batches, the
  legacy service's setting - September went as 22 requests where other
  callers send one. `fellwatch_max_submit_mb: 9` (Fellwatch takes 10 MB) and
  at most 9,000 areas a request (it takes 10,000); `max_submit_mb: 2` stays
  for the legacy service. `limit_from` picks by the service the run uses.
- **`deploy\deploy.bat`**: tests, image, image_tag, plan, and apply only
  after typing yes; red if the plan would destroy anything.

---

## 0.70.5 — A broken declared outline no longer ends a month

September's rehearsal run in the cloud (30 Nov, Fellwatch detection) stopped
after detection: "GEOSException: TopologyException: Ring edge missing" at
-123.83, 47.29 - Washington. A detection lying inside an area a producer
declared is dropped as the same harvest found twice; testing that means
overlapping the two, and one declared outline has a ring that crosses
itself, which GEOS will not overlap. The laptop's September never met it:
legacy detection placed no detection on that outline.

`detect._covers` now runs the test on a repaired copy when the outline as
delivered is refused. The copy is thrown away: the declared area goes into
the month exactly as the supplier sent it (Michael's rule), and the run log
names each such area, to send back to the supplier. If even the copy fails,
the detection is kept. Valid outlines are tested exactly as before.

Also: a run restarted from the console now updates the drop's record, so
the portal follows the new run rather than showing the one that failed.

`tests/test_supply_and_window.py`: a self-crossing declared area (the shape
that raised here). `tests/test_web.py`: the rerun shows in the portal.

---

## 0.70.4 — The readiness panel, from the first rehearsal

From Michael's run through the portal with September's files, 30 Nov:

- **The light says what is wrong, in lists.** "Can go ahead, with a
  warning" (or "Cannot be processed yet"), then a heading per kind of
  problem with one dashed line each: Wrong month, Missing, Short, Not used,
  Already sent.
- **Already sent is one line**, "19 files already sent in 2026-09/2026-09-001",
  not nineteen.
- **Each file says what is wrong with it**, on its own row. The file that
  carries the dates is the one marked red for a wrong month (before, the
  month problem showed only on its own line and the file looked amber).
- **"Not used", not "could not read".** Two PDFs (an FS72 report, the PDF
  copy of the delivery summary) were shown as unreadable. The drop check had
  read them fine and found nothing in them it uses; the portal mislabelled
  that. They are now "not used - HARP does not read this kind of file; it is
  kept with the drop". The laptop's check says the same of them.
- **Commit is at the top of the panel**, beside "Readiness".
- **"Checking your files…"** with a spinner while a drop is read, after an
  upload or a removal, and Commit is held until it is done.
- **The execution log has Copy and Download**; Download is the whole log, not
  the tail the page shows.
- The sign-in page's email and password boxes are full width.
- A check saved by an older version is redone, not shown half-read
  (`CHECK_FORMAT`).

`tests/test_web.py`: 5 more tests.

---

## 0.70.3 — The pipeline's harp commands are ones harp accepts

The first commit through the portal (September, 30 Nov, a rehearsal) started
its run, which stopped at once: "harp: error: unrecognized arguments:
--config harmac-dev". `--config` is harp's own switch and must come before
the subcommand (`harp --config X run ...`); the job put it after, in the
pipeline's run and auto-approve, in lot packages, and in the console's
Approve. All now go through `cloudrun.harp_cmd`, which puts it first.

The tests' stand-in for HARP now hands every harp command the job builds to
harp's real argument parser, so a command harp would refuse fails the tests
(six would have failed on 0.70.2). One test had been written to expect the
wrong order; it is corrected.

Also: the live log page drops its "Waiting for the job to start" note once
the job has started.

---

## 0.70.2 — The console accepts IAP's sign-in

Once IAP let people through, the console refused every request: "IAP
assertion did not verify: The pyjwt library is not installed". It fetched
IAP's public keys in JWK form, which google-auth reads only with pyjwt. It
now fetches the PEM form, which needs only `cryptography` (already in the
image). A new test signs a token here and runs the real verifier against
the PEM format, including a wrong audience.

---

## 0.70.1 — The portal's sign-in button works

First deployment, 30 Nov: "Sign in with Google" did nothing. Values put into
the pages' scripts (the Firebase settings, the return address) went through a
filter meant for onclick attributes, which HTML-escapes the quotes; inside a
script block that is a syntax error, so the sign-in script never loaded. A
new `jsjson` filter writes them as plain JSON, with `<`, `>` and `&` escaped
so a value cannot end the script. The console's data browser had the same
fault in its upload button.

`tests/test_web.py`: a new test renders every console and portal page and
has Node parse every inline script and on-click handler, so a page whose
script cannot run fails the tests instead of failing silently.

Also: console viewers can be listed one by one (`cloud.console.viewers`), and
IAP gets its own domain list (`iap_domains`): Google grants a whole domain
only by its Workspace name, and `ngis.com.au` is an alias of
`apps.ngis.com.au`. Terraform bills its calls to the project
(`user_project_override`), which the API Keys API requires.

---

## 0.70.0 — The admin console and the client portal

HARP in the cloud gets its two faces, both served from the job's image and
both working only through the bucket: they read what the job writes and start
job executions; neither runs HARP itself.

- **`harp/web/`, new.** `python -m harp.web console` and
  `python -m harp.web portal`. FastAPI and Jinja, server-rendered, plain JS
  and CSS, Leaflet carried in the image. Light theme in the HARP, NGIS and
  Harmac palette.
- **Console** (behind IAP): overview, months, runs with their maps and logs,
  live executions, library with approve, lot packages, a data browser that
  views, downloads, uploads, edits, moves and deletes anything in the bucket,
  activity, settings (auto-approve, auto-load and its target), load by hand
  (plan or load DEV/TEST/PRD), and a command box for anything the job can do.
  Admins change things; NGIS viewers see everything and change nothing (403 on
  any change, in the app). The signed IAP header is verified; the plain email
  header is never read. Writes to `state/` are refused while a run holds the
  lock.
- **Portal** (TraceMark's own sign-in, unchanged): send a month (upload to a
  draft, readiness lights from `tools/drop_check.py` plus the portal's own
  tests, type-to-confirm commit, live progress, link to TraceMark), months
  (every file sent, opened in a closable viewer), and lot packages (choose
  lots, download each package when made). A commit becomes the month's next
  submission folder (`2026-11-002` after `-001`); nothing is overwritten.
  Red - something the run cannot do without, or files for another month -
  cannot be committed. Amber can, with a warning: a category short, a file
  already sent before, a file that could not be read.
- **`harp/cloudrun.py`**: `load <target> [--from] [--to] [--plan]` exports and
  loads (or plans) in one execution, so the two cannot run out of order.
  `HARP_WHO` names who started an execution. Live progress and the pipeline,
  lot-package and lock-wait changes from earlier today are here too.
- **`cloud/terraform/web.tf`**: the two services, `harp-console` and
  `harp-portal` service accounts (the portal writes only `portal/`,
  `activity/` and the intake), run.developer on the job, IAP on the console
  with access from the config's `cloud:` lists, and the portal's own browser
  key for sign-in, so TraceMark's key is left alone.
- **`cloud/setup.ps1 -Step portaldomain`**: adds the portal's address to the
  identity project's authorised domains, one entry, nothing else touched.
  `-Step migrate` now refuses once the portal has committed drops into the
  bucket (it would delete them), unless `-Force`.
- **`harmac-dev.yaml`** gains the `cloud:` section. **`pack_source.py` 2.6**
  carries `harp/web/templates` and `harp/web/static`. `pyproject.toml` gains
  the `web` extra; the Dockerfile installs it.

`tests/test_web.py`: 29 tests. `tests/test_cloudrun.py`: 16 more.

---

## 0.68.1 — Lot packages read advices from a month's own folder

`harp lot --provenance` looks across the whole intake for shipment advices
and lot details sheets, but only inside submission folders
(`2026-05/2026-05-001`). October 2026's files sit directly in `2026-10`, so
its four advices (HAN-268, HANK-102, HANK-103, SAMW-36) were never read and
their lot packages came out without order, customer or ship date: the run
said "12 shipment advice(s)" where there are 16. Both readers now go through
`cli._intake_drops`, which lists each month's own folder and then its
submission folders. The TraceMark export was unaffected: it searches the
intake recursively.

`tests/test_cli_unbound.py`: 2 tests.

---

## 0.68.0 — A rerun changes only what changed

October was rerun on 25 November with the files Harmac had added to
SharePoint without saying (Mosaic's boom declarations, four shipment
advices). The DEV plan wanted 1,969 new harvest areas and listed 1,597 as
gone, against some 39 and 23 expected, and the four new shipments matched no
lot. Four causes, all fixed:

- **A lot list with a tab per month is read at the month's tab.**
  `January to Oct 2026 Lot List.xlsx` has one sheet per month; the reader
  took the first, so October's lots were January's - 61 of them, loaded to
  DEV, TEST and PRD as `HANJ-167:2026-10` and so on - and October's own,
  HAN-268, HANK-102, HANK-103 and SAMW-36 among them, were never read.
  `lots.lot_sheet` picks the tab named for the month ("Oct", "October",
  "2026-10"), taking the month from the drop folder when not given, and
  refuses a workbook of several tabs with none for the month rather than
  guess. A one-sheet list is read as before. The export's dispositions read
  the same tab.
- **Only what fails validation is cleaned.** Six features failed (dangling
  vertices, a sliver) and the whole month went to the cleaner: multipart
  outlines split (2,451 features became 2,927), small polygons turned to
  points, vertices stripped. Only 923 of the first run's 2,434 areas came
  through unchanged, and a changed outline is a new entity to TraceMark.
  `library.cycle` now cleans the failing features and leaves every other
  exactly as it was; a finding that names no feature still cleans the whole
  month, and says so, and lot packages (`always_clean`) are cleaned whole.
- **An outline exported before keeps its id.** Repeated place names are
  numbered in order, so taking the 23 detections Mosaic's declarations
  replaced out of the month renumbered 339 identical areas after them
  (`EU4371-0003` became `-0002`), and the id is built from the place name.
  The export now records the id every outline went out under
  (`data/tracemark/entity-ids.json`, only ever added to, written after a
  clean export) and reuses it. **Seed it before rerunning a loaded month:**
  export once from the library as TraceMark holds it.
- **A new scan does not rename a destination.** The consignee's name was
  taken from the longest advice; October's Hankuk scans read "MEG." for
  "MFG," and were a character longer, so the destination was renamed and
  HANK-100 and HANK-101, already sent, changed and were held. Now: typed
  advices first, then the name most advices give, then the earliest shipped.
- 312 tests pass.

## 0.67.4 — A permit list across several states is read

- **A workbook's permit column needs a quarter Washington numbers, not a
  half.** With 0.67.3 Alta's FP notifications stopped being taken for the
  register but were then not recognised at all: more of its rows are Oregon
  notification numbers than Washington permits (16 of the first 50), and the
  test asked for half. The exact header (`FPA #`, `Permit`...) is what keeps
  other files out - a BC `CUT_PERMIT` column still is not a declaration -
  so a quarter, and at least three, is enough. Alta's file now gives 56
  Washington permits; its Oregon and Idaho numbers are not read, and its
  Quinault reservation permits are left out at the Washington filter.
- 300 tests pass.

## 0.67.3 — A permit list is not the register

- **The supplier register needs our `Code` column.** October's late files
  included Alta's FP notifications (Date, Supplier, State, FPA #). Its
  Supplier column matched the register's signature, so the drop check sorted
  it as the supplier register - and a run would have used it in place of
  ours: search areas for its 70 names instead of every supplier who
  delivered, with nothing to say so. Its Washington permits were never read
  as declarations either. The register now needs `Supplier` and `Code`, which
  ours has and a client's list does not; the file falls through to the
  declaration reader and its Washington permits are read (Oregon and Idaho
  numbers are not Washington permits and are left out, as before). The same
  failure as January's log marks file, by a different column.
- **The rerun note in the configs is corrected.** It said January-October
  were built from Fellwatch run `2026-11-10-c`. They were built with the
  legacy service, so a rerun of one of those months uses `--service legacy`;
  pinning a Fellwatch run would change their harvest areas.
- **`.gitignore`** keeps `harp-library/`, `harp-quarantine/` and logs out of
  git: client months had been committed.
- 299 tests pass.

## 0.67.2 — Terraform for Harmac's TraceMark projects

No change to the pipeline. Deployment only.

- **`cloud/terraform/`**: HARP's job, bucket, image store, service account,
  Fellwatch key secret and access in a TraceMark project, starting with
  `ngis-harmac-tms-dev-uswe1` (`tfvars/dev.tfvars`). Google provider 7.x;
  state in its own bucket. The job is created once an image exists
  (`image_tag`). APIs are never switched off by a destroy, and the state
  bucket cannot be destroyed by Terraform. The one change outside HARP's own
  resources is a grant on TraceMark's `tracemark_integration` dataset
  (BigQuery Data Editor) so the job can load it, plus BigQuery Job User.
- **`setup.ps1 -Step key`** puts the Fellwatch key into Secret Manager: typed,
  checked that it looks like a key, through a temporary file deleted at once.
  The job reads it as `FELLWATCH_KEY`. `setup` and `job` stay for the first
  prototype in `ngis-tracemark-eo-dev` until it is retired.
- **`pack_source.py` 2.5** carries the Terraform files (never `.terraform/`),
  and reports its own version correctly (it said 2.3 since 2.4).

## 0.67.1 — Headerless boom files; Fellwatch 0.9.1

- **Boom files without their header row are read.** The boom scale export
  (boom number, scale date, mark, one row per log) usually arrives with its
  header. Three of October's arrived without one and were fixed by hand. A
  file in exactly that shape - 43 columns, a scale date sixth, a mark fourth,
  no column names - is now read with the standard layout
  (`log_deliveries.BOOM_LAYOUT`), the run log says so, and the drop check
  notes it and suggests asking the supplier to keep the header. Anything that
  merely resembles it stays unknown and is reported, as before.
- **Dates are read in the order the file writes them.** A slashed date with
  both parts twelve or under is ambiguous. The reader assumed day-first,
  which is right for some exports and wrong for the boom export, which writes
  month-first (`03/24/2026`): a log scaled on 5 October (`10/05/2026`) was
  filed under 10 May, and set aside as outside the month. Each file's order is
  now settled by any date in it with a part over twelve, and applied to all
  its dates. Files that never say keep the old day-first reading. October's
  log rows set aside as "outside the month" may have included some of these;
  worth checking when October is rerun.
- **Fellwatch 0.9.1.** Blocks under 4 ha come back as polygons from run
  `2026-11-23-a`. New optional `sources.detection.small_as` (`shape` or
  `point`) is sent as `smallAs`; blank takes Fellwatch's default; anything
  else is refused before sending. The configs and README say to pin a
  rerun of a month already loaded into TraceMark to the run it was built
  from (`2026-11-10-c` for January-October), so its small blocks keep the
  outline TraceMark already holds.
- **Tests:** 297 pass (7 new).

---

## 0.67.0 — Local fixes before the move

Everything that could be finished without a deployment. Decided 19 November
2026; see the decisions log.

- **The right run is picked.** Run folders were named by time of day alone
  (`2026-10_run-095502`), so a 14:00 run on the 12th sorted after a 09:55 run
  on the 13th, and anything taking "the latest" by name - `harp detect
  --month`, `enrich`, the month file, the desktop window - could pick the
  older run. New folders carry the date (`2026-10_run-20261119-100000`);
  `run.latest_run` orders by when a run started (its `status.json`, then a
  dated name, then when its files were written), month first. Every caller
  uses it. Quarantine folders take the full stamp too.
- **Progress a person can watch.** Every run writes `status.json` in its
  folder and rewrites it as each stage moves: month, state (running, done,
  stopped, failed, needs attention), the current stage, a one-line message in
  words, and each stage's state and time. Closed at the end however the run
  ends, including by an exception. The admin console and user portal will
  read it; it is useful in the folder today.
- **`tracemark replies` reads what TraceMark has.** It asked for
  `production_batch_reply` and `data_ingestion_reply`, which the Postgres
  platform does not have (404). It now reads `data_ingestion_job`, `_error`,
  `_output` and `_duplicate`, forward on the first of `modified_at`,
  `updated_at` or `created_at`, and reports a missing table rather than
  failing.
- **All geometry is cleaned.** The registry exemption in `validate.py` is
  removed. The monthly cycle already cleaned everything; this was the last
  place the old rule survived (reversed 19 November).
- **Declared plots dated after their lot are flagged.** A producer-declared
  plot whose stated harvest began after the lot finished carries
  `harp_lot_flag`, the lot package's metadata counts them
  (`dated_after_lot`), and the log says so. Flagged, not dropped.
- **The drop check is an upload checklist.** Each category gets a plain line
  (`summary`, with a record count); the month gets a `readiness` - ready,
  usable (can run, comes out thinner) or not ready - and a `verdict`
  sentence; and a `month_check` compares the folder's month with the dates
  of the delivery record's loads. Files for another month are a red blocker.
- **Removed:** `functions/` (an August Cloud Function shim) and `terraform/`
  (placeholder notes). Nothing imported, built or tested them; the Cloud Run
  job in `cloud/` superseded both. `pack_source.py` 2.4 no longer carries
  them.
- **`tests/test_runs_and_checks.py`.** 20 tests. 290 pass.

Not in this version: recognising log files that arrive without a header row
(needs one of October's originals to copy the pattern from).

---

## 0.66.0 — Fellwatch

**Detection now comes from Fellwatch** (`fellwatch-api-183302365043`),
NGIS's harvest detection API: the same algorithm and DIST source as the
legacy `harmac-api-test`, served with keys, runs and stated coverage. Legacy
stays, as `legacy`, for comparison.

- **Choosing.** `sources.detection.service` in every config (`fellwatch`);
  `--service fellwatch|legacy` on `harp run` and `harp detect`; a picker in
  the desktop interface, which warns when the key is missing. Every caller -
  the run, the dating call, the resume - gets its endpoint from
  `detection_api.endpoint(cfg)`, so none can bypass the choice or the key.
- **The key.** Read from `FELLWATCH_KEY` on every call, including the
  dating call. Never in code, config or logs; sent only to Fellwatch's own
  host, never to a download URL elsewhere. Missing, it stops before anything
  is sent and says how to set it.
- **What an answer was built on.** Fellwatch's `runId`, `window` and
  `coverage` are logged, and kept in the metadata of `returned.geojson`, the
  month file and `harp detect`'s output as `detection_service`,
  `detection_run_id`, `detection_window_held`, `detection_coverage`. Each
  detection carries `detection_run_id` - named apart from HARP's own
  `run_id`. Window and coverage warnings are printed as NOTE lines.
- **Repeating an answer.** `sources.detection.run_id` pins a layer build,
  for an exact repeat or a month older than the current rolling year. A
  month sent in batches pins every batch after the first to the first's
  run, so it cannot straddle a rebuild.
- **Two kinds of nothing.** HTTP 422 (area or dates entirely outside what
  Fellwatch holds) and an empty file (looked, found nothing) are reported
  apart; `DetectionError.kind` is `outside`, `empty` or `fault`, and the run
  summary says which.
- **Retries.** 429 and 5xx, and a dropped connection, are retried after 15,
  60, 180 and 600 seconds; a 429's Retry-After is honoured.
- **Reading.** Fellwatch's CSV carries WKT only (no `geo_json_str`, no
  `sce_id`); it is read with shapely. Raw responses are named with their
  service: `detections-raw-fellwatch-*.csv`.

**`tools/compare_detections.py`.** Two detection returns side by side:
counts, kinds, area, how many of each match the other, how much polygon
ground they share, and how far matched dates moved. Writes what is only in
one, and the date shifts, as GeoJSON for QGIS.

**`tools/harp_status.py`** checks Fellwatch's health endpoint, and the legacy
service as its own line.

**`tests/test_fellwatch.py`.** 22 tests, no network.

---

## 0.65.0 — Cloud Run

**`harp/cloudrun.py`.** Runs one HARP command as a Cloud Run job with its
state in a bucket: takes a lock, copies `data`, `harp-library` and
`harp-quarantine` down, runs the command, copies back what changed - new and
changed files up, removed files deleted - and releases the lock. A failed
command copies nothing back, so the bucket stays as it was; the exception is
`tracemark`, after which the state always goes back up, ledger first, because
a load that half-wrote has still changed TraceMark. Commands: `harp`,
`export`, `tracemark`, `check`, `status`.

**`cloud/`.** The Dockerfile (Python 3.13, Tesseract, Poppler, the NGIS
libraries as wheels, HARP editable in `/app`) and `setup.ps1`, which sets up a
project (Artifact Registry, a versioned bucket, the `harp-runner` service
account), builds, migrates the laptop's state, deploys the job, and for prd
copies the image proven in dev rather than rebuilding it.

Not in the image: `ngis-eo`, whose detection functions HARP never calls, and
`tracemark-eo`, which HARP never imports. `bcparcel` is.

**`pack_source.py` 2.2.** `--cloud` writes `harp_cloud_build/`, the source
plus the wheels and the Dockerfile at its root. `cloud/` is carried in both
modes; the wheels never go into the zip or the repo.

---

## 0.64.0 — Chip pile linkages

**`tools/tracemark_export.py`.** Suppliers and harvest areas link to the chip
piles they fed, so TraceMark's Chip Piles screen shows the ground behind each
pile rather than none. A load's pile is its species (`SPECIESID`), and the
delivery record names the supplier and month. A supplier links to every pile
its loads were tipped on; a harvest area links to the piles its supplier-months
fed - the footing of the inbound batch that lists it, so a supplier delivering
two species in a month links its areas that month to both. No volume. Baled
storage and discharge destinations still carry none: tying them to ground
means tracing lots to warehouses and ports.

Shipment advices are now read from the intake folder by default, where the
drops put them. `--advices data/advices`, as the README had it, pointed at an
empty folder and exported no shipments, ports or warehouses without
complaint; a run that finds no advices now warns.

Specification: `docs/Harmac_Pacific_TraceMark_Ingestion_Schema_v1_2.md`.

---

## 0.63.0 — Export matches the TraceMark team's adjustments

Asked for by Sarah Partridge on 22 October and confirmed by Paul Merenda on
26 October. **`tools/tracemark_export.py`:** supply sources are written as
`sce_type` `Supplier`, the type TraceMark's Suppliers module reads. On every
row with geometry, `country`, `province` and `district` are left empty for
TraceMark's geo match; rows without geometry keep the country and carry a
two-letter province code. Each harvest area carries a linkage to every
supplier that delivers it, in any month. **`harp/tracemark_bq.py`:**
`created_at` is stamped when a row is loaded, since ingestion picks rows up by
a recent `created_at`; it was already outside the fingerprint.

Export only: the library keeps the regions it resolved. Nothing resent to
DEV - the next load is October's, and it will resend nearly every entity
under its key and list the 87 old `SupplySource` rows as gone, not deleted.

Specification: `docs/Harmac_Pacific_TraceMark_Ingestion_Schema_v1_2.md`.

---

## 0.62.0 — HARP writes the TraceMark tables to BigQuery

**`tools/tracemark_load.py`**, over **`harp/tracemark_bq.py`**. Paul Merenda
asked for HARP to write to the `tracemark_integration` tables directly. The
loader reads the exporter's output and sends only rows TraceMark has not been
given, recording what it sent in a ledger per target
(`data/tracemark/ledger-<project>-<dataset>.json`). A row is fingerprinted
without its export stamp, so re-exporting nine months sends nothing that has
not moved.

**Safe by default, because TraceMark's handling of updates is unconfirmed.**
A changed entity or batch is sent again under its key. A changed shipment is
held and listed - a new version restarts its DDS - and goes only with
`--resend-changed-shipments`. A row gone from the export is listed, never
deleted. Nothing is written without `--go`. Every row is checked against the
schema and every geometry for validity before the first job. Tables go in
reference order, one load job each, applied whole or not at all; the ledger is
saved after each, and a failure stops the run. An empty ledger against a
target already holding rows is a stop.

**`replies`** reads the four reply tables from a `modified_at` watermark,
writes CSVs and counts by status.

**Points carry `display_geom`**: a closed, counter-clockwise, 64-segment circle
of the stated area, for TraceMark's maps (Paul's request). 5,422 of the 5,435
points in January-September; the rest have no area to size one by.

The target is the config's new `tracemark` section, present in `harmac-dev`
only.

Tests: `tests/test_tracemark_bq.py`, 15, with BigQuery replaced by a fake.
Full suite 237.

---

## 0.61.0 — every unit under a declared permit is kept

**Declared permit units are P1a, not P2a.** 0.60.0 resolved Manke's 20
permits to 34 units and sent them to detection as places to search; only the
8 with harvest showing between July and September reached the month. Most of
Manke's permits are numbered in 2024 and were cut before the window opened,
so detection was discarding declared origin. A supplier naming a permit for
the month's wood, with the boundary from the state register, is the same
footing as a register block named by a mark on a delivery: finished, direct,
and not searched. Every unit under the permit is declared, because the
supplier did not say which one - a small over-declaration, in the safe
direction. Applies to every supplier-declared permit (Manke, Willis). Permits
HARP finds itself by company name in FPARS are unchanged: still searched.

**A detection inside one gives way to it.** The rule that drops a detection
sitting half or more inside a producer's declared area now covers declared
permit units too (`detect.is_declared`), in the month build and across months
in a lot package. Manke's county search area overlaps its own permits, and the
same ground would otherwise be declared twice. Register blocks named by a mark
are not covered - they never were.

**Being P1a, they are read back.** A lot reaching a supplier's deliveries reads
P1a and P1d areas from the two months before, so September's declared units
reach October and November lots through Manke's deliveries, and sit in the
`MANKE:<month>:P1` batch in the TraceMark export.

**The run counts declared areas by tier.** It said "35 will join the harvest
areas at P1d" for one producer area and 34 permit units.

Tests: 4 more in `tests/test_declarations_workbook.py`. Full suite 222.

---

## 0.60.0 — Manke's monthly workbook, and declarations that reach their deliveries

**A permit workbook is read.** `harp/declarations.py` now reads `.xlsx`
declarations as well as CSVs and scans. Two layouts: a sheet with a permit
column, and Manke's - an owner on a line of its own, its units beneath with a
volume and the Forest Practices numbers in a notes cell (`FP# 2424760,
2424761` is two permits). Recognised by contents. A workbook needs an exact
permit header holding seven-digit numbers, or `FP#`-marked numbers in its
cells, so the source register's `CUT_PERMIT` column does not qualify. None of
the 48 workbooks on hand, the 35 in the intake among them, is mistaken for one. The month in the
header ("Sept 2026 Volume") is checked against the run and a mismatch is said.

**Declared units now reach the declarant's deliveries.** Units resolved from
permit numbers carried the landowner as their supplier and no supplier code,
so the link step gave them no delivery and no walkback could reach them. The
Willis path had the same gap; it was never exercised end to end. Each
declaration file is now matched to a delivering supplier by its name, against
the month's delivery codes, and every unit it resolves carries that code.
`ProducerName` keeps the owner the declaration names. Two suppliers declaring
one permit each get their own copy. A file naming no delivering supplier is
said to be linked to nothing.

**Entries with no permit are listed, not dropped.** Volume a supplier declared
with nothing to place it by - Hancock's third-party land, Fort Lewis, a yard of
mixed DNR logs, Weyerhaeuser's `V` units - is logged with its volume and kept
in the run report under `declared_without_permit`.

Unchanged: resolution is the same FPARS lookup, the units are P2a and narrowed
by detection, and everything downstream - library, walkback, TraceMark export
- takes them as it takes any other area.

`tests/test_declarations_workbook.py`: 7 tests. Full suite 218.

---

## 0.59.0 — the TraceMark export, against TraceMark's own schema

**The export is rewritten.** It followed the Drax data model; TraceMark's
integration schema is fixed, shared by 31 instances, and traces through
batches. `tools/tracemark_export.py` now writes `sce_base.jsonl`,
`production_batch.jsonl` and `transaction.jsonl`, shaped exactly as the
`tracemark_integration` tables, plus `export_report.json`. The column
definitions are kept in `harp/reference/tracemark/` and every row is
checked against them by `harp/tracemark_schema.py` before anything is
written.

**Each harvest area is written once.** 20,150 library features over January
to September are 9,185 pieces of ground: identical geometry, or the same
block cleaned differently, is one entity, carrying its latest outline
verbatim. The month and the supplier moved out of the key and into the
batches. 135 entities changed outline between months; the history is in the
report.

**Batches.** Inbound: one per supplier per month, listing its harvest areas,
and a `:P1` subset of log-arrival and declared areas for lots reaching back
into that month. Outbound: one per lot, `<lot>:<month>` because lot ids are
reused, listing the inbound batches its walkback reached. TraceMark builds the
footprint; for all 689 lots it contains every plot of the HARP lot package.

**Removed:** `sce_custom_*`, `sce_linkages`, delivery, production and recipe
transactions, `event_time`, the replay, the digester entity, month-keyed
harvest areas. Shipments remain, one line per advice, naming their lot.

---

## 0.58.0 — scanned shipment advices read column by column

**Scanned advices put junk in the record.** A scan's two-column header was
read as one page, so the Ship To block ran into the customer mark. September
2026's three advices also carry the scanner's own text layer (GlyphLessFont),
which HARP took as an export: HAN-267's mark came through as `Noe    anal` and
its destination ended `Noe woo`. Every scan - no text layer, or a scanner's -
now has its customer mark and Ship To read again by OCR one column at a time,
the page cut at the `Ship To` label and the voyage line, at 400 dpi. The rest
of the sheet still comes from the full page. The read is cached beside the
PDF as `<name>.columns.json`. Exported advices are read as before.

**A mark that does not name its lot is dropped.** It is logged and kept as
`customer_mark_unread`, not written to the record.

**No doubled commas in addresses.** Lines ending in a comma are joined
without a second one; on a scan `,,` is read as `.,` (`CO., LTD.`).

**The record takes bales, units, air-dry percent and disposition from the
advice** where there is no lot details sheet. The sheet still wins where both
say. The missing-sheet warning now names only what is still missing.

**Effect on the TraceMark export.** Destination names come from `ship_to`,
so scanned consignees now carry their real address.

---

## 0.57.0 — the walk has a total order, and the tables carry it

**The walkback's result depended on the order of the delivery file.** Loads
sharing a timestamp were taken in whatever order the file listed them, and a
third of the client's loads carry a date with no time of day. Shuffling the
file changed the declared supplier set for about a quarter of all lots. The
walk now orders by arrival time and then by `LOADID`, a unique number on
every load: 714 of 714 lots identical under shuffling. This changes which of
two equally-timed loads is taken, so declarations move at the margin; it is a
determinism fix, not a change of method.

**The TraceMark tables now reproduce the walk.** TraceMark will apply the
200% walkback itself, from the deliveries and each lot's recipe. Run from the
exported tables it agreed with HARP on 8% of lots, because `shipment_date` is
a DATE and small lots are satisfied inside a day. Transactions now carry
`event_time`, the full timestamp, taken from the walkback's own reader. A
walk ordered by `event_time` then `load_id`, descending, matching deliveries
to recipe lines on `item_code`, reproduces HARP on 689 of 689 lots.

**One production batch per lot, carrying its recipe.** The separate Reclaim
transaction is gone. Line 01 of a Production transaction is the product; the
following lines are the recipe, one per pulp group per production run, chip
mass at 100% from `chips_required`, with the run's end in `event_time`.

**Inbound batch is the supplier ID**, carried in
`production_batch_keys_batch_id` on every delivery. Supply sources are static
entities keyed by supplier ID: 756 monthly rows became 87.

**Deliveries carry the pulp group in `item_code`**, which is how a recipe
line is matched to the deliveries that can satisfy it. `PRODUCTID` was there
and is `CHIP` on every load. The group comes from `harp.pulp_groups`, the
table the walkback reads, so SPF is fir per the 21 September ruling although
it has its own pile, and January's 17 `MIXED CE` loads are cedar - the
export had written them with no pile.

**252 barge loads had no weight.** Recorded in VU with BDT blank; the
walkback converts them and the export did not. Converted through
`bdt_per_vu` now and marked `derived-from-vu`.

**Shipments**: the transaction header is the order number; `purchase_order_id`
is the mill order, matching the Production row, where it had been the
customer's PO and joined to nothing; the ship date is taken before the order
date, which had HAN-267 shipping a week before its production ended.

**Smaller**: supply-source geometry is null where the register has no
coordinate, rather than `[NaN, NaN]`, which is not valid JSON; country is
derived from the register's state rather than truncated from it, which had
made California "CA"; destinations are keyed by consignee code; a catch-all
baled storage entity gives every Production and Shipment an endpoint;
`sce_source` is populated on every entity.

---

## 0.56.0 — the walkback reaches the tables, and two names used before they existed

**The 200% cut was not in the TraceMark tables at all.** `sce_linkages` said
which harvest areas sat behind a month's deliveries, which for one lot is the
whole month's intake of its species: for NAK-3, a 27 tonne lot, 2,340 harvest
areas. True, and useless as a declaration. The cut that makes it a
declaration lived only in the lot packages.

`sce_linkages` now carries `batch_id` and `batch_supplier_bdt`. An edge with
a batch exists where that lot's walkback reached that ground; an empty batch
is the month-wide entity graph, so what was built against the old shape still
works. Two added attributes rather than a new table, which is the latitude the
Drax model already takes with `supply_chain_depth` and `precision_tier`.

The selection runs HARP's own `walk` and `lot_reaches`, groups runs per lot
id as `_by_lot` does, reaches back two months for log-arrival and declared
plots, and applies the same two reductions a lot package applies. Getting
there found three faults in the first cut, each of which looked like a
methodology difference:

- Keys rebuilt from the walk rather than copied from the graph edge. The
  walkback knows supplier codes the register does not list, so this invented
  entities: 17,283 endpoints naming a row that was not in `sce_base`.
- No reductions at all, so GLAT-156 came out at 4,078 plots against its
  package's 1,104.
- Each run of a multi-run lot emitted its own edges. GLAT-156 is made in two
  runs, so every plot was written twice - exactly 2x, which reads as a
  methodology difference and is a missing group-by.

Verified against lot packages built from the same library, on total declared
area: K-317 +1.02%, GLAT-156 +0.99%, HAN-265 +0.93%. Just under 1% over on
each, on the conservative side. The residual is `_one_block_once` keeping a
different representative where two months cleaned a block differently.

**`harp lot` crashed without `--provenance`.** `advices` was assigned only
inside the provenance branch and passed to `pull_geometry` unconditionally, so
the command wrote its walkback CSV, raised `UnboundLocalError`, and produced
no geometry - the walk looked like it had worked. Found by running the command
plainly while checking something else.

**`harp areas --missing --register` raised `NameError`.** `mills` is imported
in `cmd_mills` and was used in `cmd_areas`, on the line meant to build the
worksheet.

Both are one-liners. `tests/test_cli_unbound.py` now walks every `cmd_`
function's AST and asserts each name it reads is bound, so the next one is
caught by a test rather than by somebody running the command.

**Chip masses in the exporter were understated by about 40%.** The Reclaim and
Charge rows carried the lot's pulp invoice weight apportioned by the lab
furnish - 26.9 tonnes of pulp from 26.9 tonnes of chips. A kraft mill runs
nearer two to one and the ratio differs by species, cedar taking over half
again as much volume as fir for the same tonne of pulp. The exporter now
imports `chips_required` rather than restating the arithmetic, so the two
cannot drift apart; `tests/test_tracemark_export.py` asserts they agree.

**Dates were sliced, not parsed, and the slice was right two months in
three.** `shipment_date` is NOT NULL. Harmac send the delivery record as
`.xlsx` some months and `.csv` others: an xlsx column arrives as a pandas
Timestamp whose `str()` is `2026-08-02 00:00:00` and ten characters of that is
correct, while the same column in a CSV arrives as `7/4/2026 14:32` and ten
characters is `7/4/2026 1`. All 3,047 of July's delivery rows carried a
malformed value. The shipment advices gave `17-Jul-2026`, sliced to
`17-Jul-202`, losing the year. An unrecognised value now returns empty rather
than a guess: a missing date is rejected at ingestion, a wrong one gets
published.

**The chip silo level is removed.** The silos are species-segregated hoppers
that feed the digesters and are kept perpetually topped up - Harmac never let
one fall below about half - so movement into a silo is continuous,
undocumented, and carries no information a declaration could rest on.
Modelling it meant deriving a Charge transaction from a Reclaim that was
itself derived: a second invented hop between two invented endpoints. Reclaim
now runs chip pile to digester directly. Four transaction types instead of
five. Appendix A's silo capacities go unused; if Harmac ever meter the draw,
the hop comes back.

**One digester carries the transactions.** Harmac record which lot was made
but not which of the three vessels made it, so attributing a lot would be a
guess written into a traceability record. A catch-all entity carries every
Reclaim and Production row and the three real vessels are written with nothing
pointing at them, so the plant is described honestly and the attribution can
arrive without the entity list changing.

**The mill's own plant is static, and keyed without a month.** Piles,
digesters, baled storage and discharge destinations each get one row for the
whole export instead of a copy per month, so the master list is the entity
list. Harvest areas and supply sources keep their month, because what they are
is month-specific.

**`LOADID` and `SOURCEID` have columns.** They were in the data and could not
be found, which is worse than absent: the truck's `LOADID` was written to
`production_batch_keys_batch_id`, a field meaning production batch, and the
delivery's `SOURCEID` sat inside the free text of `from_description` as
`Alta Forest Products (ALTA-TACOMA-RL)`. `production_batch_keys_batch_id` is
now empty on a delivery row - a delivery belongs to no production batch, which
is the premise of the walkback.

**Transactions are written in two files, by grain**: deliveries and shipments
at load grain, Reclaim and Production at lot grain.

**Shipment advices are a corpus, not part of a drop.** Reading them out of
each month's folder found one document in August and none in September, which
looked like a parsing failure and was not: the drops do not contain them. The
exporter takes `--advices` and groups each advice by the month it shipped in,
which took the shipment count for January to September from 1 to 12.

**Discharge destinations are resolved per consignee, once for the whole
export.** Six of the eleven readable advices are scans; OCR reads most of each
correctly but the Ship To block sits beside three other columns and comes out
interleaved, so K-317 gives `7, 2026 onan STATES, ved, THILMANY` where its
digital sibling K-319 gives `MARINETTE, WI, UNITED STATES`. No
punctuation-collapsing merges those, because one is not a place name. The pick
prefers a digital advice, the grouping is Harmac's own lot numbering, every
raw string is kept in `spellings_seen`, and `from_scan` marks the consignees
that could only be read from a photograph. Resolving per month instead put one
consignee in the master list twice.

**The exporter takes a range**, `2026-01..2026-09`, because the cut reaches
back beyond each lot and a reach-back month must be in the export or its
entities have no row in `sce_base`. A narrow export says in its log which
months it could not reach.

**Internal documentation brought up to date.** `HARP_Design_v1_3_0.md` gains
§14 on the export and rewrites appendix B, which had recorded a seven-field
`sce_base` guessed from the Domtar deployment and the words "not built".
`HPA1_Decisions_Log_v1_8.md` adds 8 and 9 October — it had stopped at 21
September — and settles the 19 August entry that still read "This needs a
joint decision and has not yet been put to Nathan" about the FIFO/LIFO
conflict, which the lot-mass anchor resolved. The README documents
`tracemark_export.py`, which it had never mentioned.

---

## 0.35.x — a class with no name, and a list printed before it was tidied

**A class the raster carries and its own table names with an empty string.**
Not a lookup failure - an unknown code becomes "class 47" - but a published
name that is blank, which reached a real month on 31 features.

Such a class is now dropped from the mix and the rest reweighted. A
placeholder was considered and rejected: it reads as a species and is not
one. Where dropping it leaves a feature with nothing, the feature has no
species and the gaps stage estimates it from neighbours - which is a real
answer rather than a label for a hole.

The classes are named in the log with a count, because a class the raster
carries and its table does not name is a fault in the published asset and
saying which one is the only way to find out.

**And the written-file list is deduplicated before it is printed** rather than
after. The fix was there but sat below the loop that prints it, so the
returned value was right and the log still showed the month file twice.

## 0.44.x — a submission too large to post

March came to 39.76 MB and the service refused it with HTTP 413, where
January was 1.29 MB with the same number of features.

How large a month is depends on how much of it dissolves into a district. A
district polygon swallows thousands of pool blocks into one outline; without
one, those blocks stay separate and carry every vertex. Which districts a
month has follows from who delivered, so it varies month to month and cannot
be hoped about.

**The submission is now sent in batches under what the service accepts** -
25 MB by default, `sources.detection.max_submit_mb`. The parts are the same
parts, so nothing about what is searched changes; each batch is a job of its
own and their detections are read together. A month that fits is sent as it
is, in one piece, as before.

## 0.55.3 — the register outage warning crashed instead of warning

`run.py` set `outcome["service_failures"]` three hundred and forty lines
before `outcome` existed. The line sits inside the branch that fires when
more than a tenth of a month failed on a service call rather than on its
data - so the one code path whose whole job is to tell somebody a register
outage had ruined their month raised NameError and killed the run instead of
saying so.

It could only ever fire during an outage, which is why it sat there
unnoticed. The BC tenure register stopped answering mid-run on 8 October and
that is how it was found.

The count is now taken where it is measured and folded into the outcome where
that is built. A test reads the source and asserts the ordering, because
reproducing the fault needs a live outage.

## 0.55.2 — the hole threshold meant nothing, and the cleaner leaves two things behind

**`hole_threshold` was 99999 ha**, which is every hole this data will ever
hold, so `fill_or_split` could never reach its split branch. Every hole was
filled - 246 of them in January, 63.7 ha of ground the producer says was not
cut, declared as harvested. The setting had a documented rationale it did not
follow: a reserve of a few hundred square metres is rounding, and 99999
hectares is not a few hundred square metres.

Now 1.0 ha: below it a hole is filled, at or above it the block is cut open.
A round number, and one that holds up when somebody asks why. A hole worth
excluding from a declaration is a reserve a person walked around, and in this
supply base those are hectares rather than fractions of one. On January: 235
holes filled, the 11 real reserves cut open, and what the month over-declares
falls from 63.7 ha to 42.0 ha of 8,127 - half a percent.

**`harp_area_ha` went stale the moment the cleaner split a feature.** Every
part of an exploded multipolygon kept the parent's total while `Area` held the
part's own: 673 of January's 872 features disagreed, one of them reading
27.8 ha against an `Area` of 0.018 ha. `Area` is the field EUDR reads and the
only one that has to be right, so it is now the one the other follows. Five
modules read `harp_area_ha`, and anything computed from it after cleaning was
wrong.

**`ProductionPlace` stopped being unique.** January staged
'AA545; F-0001_001' on both a polygon and a point. The cleaner's
`inherit_properties` strips an existing `_NNN` and renumbers from `_001`
within whatever operation is running, so a second round of suffixing collides
with the first. That belongs to eudr_clean and wants fixing there, but
uniqueness is HARP's claim to make, so HARP now guarantees it: a duplicate
takes the next free number, found rather than assumed.

Neither of the last two was caught by validation. A stale area field is not a
finding at all, and the duplicate name was only Recommended - which is why
both reached a staged month.

## 0.55.1 — a declaration cannot belong to a month that had not produced it yet

0.55.0 let the arriving drop decide the month, and went one step too far. Of
the 40 declarations it recovered in January, 25 were wood that sat - the case
it was written for - and 15 had production dates in February, March, April and
May. A boom Mosaic handed over in January whose chips were not produced until
April cannot have fed a January lot, and declaring it there puts ground in a
month that could not have consumed it.

Production entirely after the month is now skipped and counted. Production
before the month, or spanning it, is kept as 0.55.0 intended. Nothing is lost
by skipping: the producer sends the same boom again with the drop for the month
it was produced in, and all 15 of January's were already filed under theirs.

January: 104 distinct declarations in the drop, 89 declared - 64 produced in
the month, 25 that sat, 15 skipped. Across the whole intake the recovery is
319 occurrences rather than 0.55.0's 574; the 255 difference is the forward
production that each belongs to a later month.

The old filter was wrong about wood that sat and right about wood not yet
produced. Both halves now hold.

## 0.55.0 — a declaration belongs to the month it arrived in

A producer's declaration was filed by its production dates, and anything
whose production fell outside the month being run was discarded. The log said
"outside it" and the run carried on.

That is wrong for wood that sat. Mosaic handed us a boom with the September
2026 drop: cut July to December 2025, produced 19 December 2025. A September
run dropped it. Nothing downstream recovers that - the lot walkback reaches
two months, so a feature filed under a production month nine months earlier
is beyond reach, and widening the window to find it would be absurd.

The month a declaration belongs to is now the month it arrived in. The
producer handing us a file is the statement we have: Mosaic sending a boom
with the September drop says this reached the mill in September, which is
better evidence of what a month consumed than any date inferred from the
file. `month` is recorded on every feature as `harp_declared_in` and no
longer selects; the production dates stay as `harp_production_months`, so an
auditor asking why a 2025 cut sits in a 2026 month has both halves.

**574 declared features across the intake were being thrown away** - a third
more declared ground, all of it P1d, the highest tier there is. Per month:
+57 in August against 64 kept, +95 in May, +82 in March, +61 in January.
Files the client had already sent, already carrying geometry.

A month's log now says how many of its declarations were produced before it,
because that is a real thing about the supply and somebody will ask.

This also ends the copying of a boom into every month its production dates
touched - a workaround for the filter it replaces. One copy, in the drop it
came with. Existing duplicates are redundant rather than wrong: a boom in
three folders declares in those three months either way.

Every library month wants rebuilding, and a lot package already delivered
will come out with more ground than the copy the client holds.

## 0.54.0 — the record says where the lot went

A lot package could say what a lot was made of and where the fibre came from,
but nothing about the shipment: no invoice, no customer order, no vessel, no
destination, no ship date. Those six are on the mill's shipping advice, which
nothing read.

`harp/shipment_advice.py` reads one. The sorter recognises it as
`shipment_advice`, the advices are gathered across the whole intake - a lot
made in July ships in August and its advice arrives later still - and the
provenance record carries a `shipment` block for any lot that has one.

**Half of them are scans**, printed and scanned rather than exported, with no
text layer. Those are read through OCR and the result cached beside the file.
`pytesseract` and `pdf2image` are optional: without them a scanned advice
reads as empty and says so.

What OCR made necessary, each found on a real sheet:

- a decimal point read as a comma - an air-dry percentage of 93.7092 comes
  back as 93,7092
- the heading read as "Milli Shipment Advice", so a sheet is recognised by
  two of its three title words plus an order number or a voyage rather than
  by an exact match
- the order number prefixed with a dash or an underscore and its label
  printed "Order No,", so it is found by its shape - HP, six digits, a dash,
  three - rather than by the label beside it
- the customer mark mangled to "eae    en", so the lot is taken from the item
  row, which is tabular and reads cleanly

And three faults of the reading rather than the scanning: the title sits
several hundred characters into the layout text, so a short search window
missed it; the right-hand address column was sliced from the label's own
column and cut the first letter off MARINETTE; and the address ran on into
the voyage line below it.

## 0.53.4 — plot names are made unique after the cleaning, not before

Two plots in GLAT-156 and HAN-265 were both called AA589-0001_002: 12 ha and
50 ha, on ground that does not overlap at all.

Cleaning makes names of its own. Exploding a multipolygon numbers its parts
_001, _002, and one of those can land on a name that already exists. The
numbering pass ran before the clean, so it never saw them.

It runs last now. And it looks for a free name rather than taking the next
number on the assumption it is free, which was the second half of the same
fault.

Worth knowing why so many need numbering at all: a producer numbers the parts
of a declared area within its own month, so part _001 of a mark in May is not
the same ground as part _001 in June. GLAT-156 spans three months, and 46 of
its 49 colliding pairs are different ground under one name.

## 0.53.3 — a package does not thin vertices a second time

The library's geometry is cleaned when the month is built. With 0.53.2 making
every package clean as well, the same boundaries were thinned again - and
again on every rerun, compounding each time. One run reported fifteen features
losing between two and 431 vertices apiece, on geometry that had already been
through the same pass.

The package now cleans with `remove_proximate_vertices` off. What it needs
from a cleaning pass is the holes opened and any duplicate the union
introduced removed; the producer's boundaries do not want moving twice.

A month is unchanged.

## 0.53.2 — a lot package is cleaned whether or not anything required it

0.53.1 set `hole_mode: fill_or_split` in both configs, and the three packages
rebuilt against it still carried their holes. The setting was never reached:
the cycle only cleaned when a Required finding was standing, and after the two
agreed suppressions none was. A hole is a recommendation, not a requirement,
so a package with nothing required of it went out uncleaned.

`cycle()` takes `always_clean`, and the lot path sets it. One cleaning pass
now runs on every package regardless. A month is unchanged: it cleans when
something requires it, as before.

This change was written when 0.53.0 was prepared and was not packaged with
it, which is why the config landed without the code that reads it.

## 0.53.1 — holes above the threshold are cut open rather than left

The client returned lot packages over holes in the geometry. `hole_mode` was
`fill`, which fills a hole below `hole_threshold` and leaves anything larger
alone, so an 18.4 ha reserve inside a 65 ha block survived into GLAT-156.

Both configs now use `fill_or_split`. Below the threshold a hole is filled, as
before. Above it the block is cut open with a five metre corridor to its
nearest edge: the ring opens, the parts overlap nowhere, and the ground given
up is about a hundred square metres rather than the eighteen hectares filling
would have declared.

Requires eudr_clean 0.5.8.

## 0.53.0 — a lot package is checked the way a month is

GLAT-156 came back from an outside check with 140 overlapping plots. Most are
Mosaic's declared blocks overlapping each other, which is their export and
theirs to correct. Thirty-three were ours.

**A month can only see itself.** The month build drops a detection sitting
half or more inside an area the producer declared that month - the same
harvest, and the producer's word for where they cut beats a satellite's
reading of it. A block Mosaic declared in June and a detection of that same
ground in July were each correct in their own month, and only meet in a
package, which is the first place several months sit together. Nothing
re-checked there.

The same test now runs over the finished package, across every month in it.
GLAT-156 goes from 1,137 plots to 1,104.

**And the package is now validated and cleaned before it is written** -
validate, clean, validate again, with the library's own settings, passes and
suppressions. A package is what reaches a customer, so it is held to the
standard the library is held to. A package that does not pass is written to
`lots/failed/` with `-FAILED` in its name, so it cannot be sent by reaching
for the obvious file.

The provenance record says it was checked, against what, and whether it
passed. Not the findings - those are ours to act on, and a list of them in a
customer's document invites a conversation about rules rather than about
origin.

**The log said one month while reading three.** It names the months the
walkback touched, and reads those plus the months it reaches back into for
plots that arrived later. The two it did not name held 417 of GLAT-156's
1,137 plots, including every declared area the detections were overlapping -
which is how this stayed hidden, and what sent the first investigation to the
wrong file.

## 0.52.1 — a blank cell is blank, and a lot keeps its customer

GLAT-156's record went out naming its end user as "nan".

Two faults behind it. A blank in a spreadsheet arrives as a float nan, which
is truthy, so `str(value or "")` yields the literal string. Cells are read
through a helper now that treats nan, NaT and None as empty, and a real zero
as a zero.

And the lot is named for its largest run, but a field that run left blank is
still the lot's. GLAT-156 is two rows: the larger carries 321.7 Adt and no end
user, the smaller 298.7 Adt and Glatfelter UK. Named for the larger alone, the
record had no customer at all. The lot now takes its customer and its
specification from whichever run has one.

## 0.52.0 — a clearing inside a town is not a harvest

A change detection inside a broad search area finds any disturbance, and a
subdivision being cleared reads much like a cut block. One cedar lot carried
thirty plots in metro Vancouver, five of them on the flat in Richmond,
Surrey and Burnaby.

A detection whose ground falls inside built-up land is now dropped at join
back, beside the rules that drop a weaker attribution and a detection inside
a declared area. The layer is StatCan's population centres of ten square
kilometres and over, and the Census Bureau's urban areas, clipped to the
northwest and merged - 264 areas, in harp/reference.

Only detections. A registered cut block or a producer's own declared area
that happens to sit inside a town boundary stays: that is somebody's tenure
and their word for it, and a census layer does not overrule it.

It is built-up land rather than municipal boundary, so the Cypress slope
above West Vancouver and the farmland east of Surrey are untouched - they are
neither town nor, on this evidence, wrongly found.

The layer was built with tools/built_up_areas.py. A first attempt filtered
the Canadian file on its PCTYPE field, read as StatCan's small/medium/large
classing. It is not: that kept Aldergrove, Chemainus and Sooke and threw away
Vancouver, Victoria and Calgary. Extent says the same thing without needing
the code to mean anything.

## 0.51.1 — a block the months cleaned differently is one block

Numbering the repeated names left the ground still counted twice. Eighteen
pairs of SAMW-34's polygons overlapped, and sixteen of them lay all but
exactly on top of one another: `95381` as 55.138 ha from July and 54.901 ha
from May, a fifth of a percent apart. Each month is cleaned on its own, so
the same block comes back with a vertex here or there removed, and
exact-geometry keying cannot see those as one.

Collapsed now, but only where all four agree - the same place, the same tier,
all but entirely overlapping, and within five percent on area. Fourteen of
SAMW-34's plots went, and 1,652 ha of package became 1,417 ha of forest.

The four pairs that remain are not duplicates and are left: a 1.27 ha
detection sitting inside a 20.5 ha registered block overlaps it entirely and
shares neither name nor tier, and a parcel and the block within it differ on
both. Two of those survive to the finished package, correctly.

The months and routes of a collapsed plot are kept on the one that stays.
Needs shapely; without it the plots are left as they are and numbered as
before.

## 0.51.0 — every plot in a package has a name of its own

With the duplicate geometry gone, twenty of SAMW-34's plots still shared a
ProductionPlace with another. A place is numbered within its own month, so
the same name in two months is no promise of the same ground - and sometimes
plainly is not. `95381` is a 55.1 ha block in July and a 54.9 ha one in May,
the same block cleaned differently. `A2297-0001` is a 20.5 ha registered
block in May and a 1.27 ha detection under the same mark in July.

They are numbered rather than merged, as `95381-0002`. Merging the first pair
would be right and the second wrong, and nothing in the data says which is
which; two plots let a reader judge, where a silent merge decides for them.
The first keeps the name it arrived with, and `harp_place_as_built` holds the
name each was built under so the mark stays readable.

## 0.50.4 — the same ground is carried once

SAMW-34's package held 241 features, and 73 of them were duplicates: 35
pieces of ground carried two or three times each, the same geometry under the
same mark.

A plot is filed in every month whose window it falls in, and a walkback
reaches back through the months either side of the lot, so the same block is
met in May and June and July. The package was keyed by month and place, which
kept it once per month.

It is keyed by the geometry now - identical ground is one feature, whichever
month it was found in. Keying on the mark would have been wrong: a place is
numbered within its own month, so the same name in two months is not a
promise of the same ground, while the same coordinates are.

`harp_lot_month` now lists every month the ground was reached through rather
than one of them.

## 0.50.3 — a PDF reaches the sorter at all

0.50.0 taught the sorter to recognise a lot details sheet, and 0.50.2 made a
missing PDF reader say so. Neither mattered: the sorter skipped anything that
was not a spreadsheet before classify ever saw it, so every sheet in the
intake was invisible and a provenance run reported none of them.

`.pdf` is now readable. The three fixes only work together - the sorter has
to see the file, recognise it, and have something able to read it.

## 0.50.2 — three faults the first record showed

**A missing PDF reader was invisible.** Without pdfplumber every sheet in the
intake goes unseen, and the records come out without the mill's numbers -
which reads as though the sheets were never filed. It is now said plainly,
with the one-line fix, and the sheet count is reported whether it is fifteen
or none.

**A weight with no number was still written**, as `{"unit": "kg"}`. A unit
with nothing beside it reads like the reader failed rather than like the mill
never gave it. Only weights with a value are carried now.

**The message pointed at the wrong fix.** A missing details sheet said to
supply it in the profile; the sheet is a file, and it belongs in the month's
intake folder. The two cases are now said separately, each naming where its
own answer comes from.

## 0.50.1 — no evidence block where there is no evidence

The profile shipped with an empty `supporting_evidence` block holding two
empty lists. There are no certifications or supporting documents to carry, so
the block is gone rather than stubbed, and the record omits it. The shape to
write is left as a comment for when there is something to put in it.

## 0.50.0 — a lot package can carry its provenance record

`harp lot --provenance` heads the package with a record naming the lot, the
mill, the product, what it is made of, and how the areas below it were
arrived at. Off by default; the package is unchanged without it.

Three sources, and nothing invented between them. The lot list gives the
identifier, the customer and the production window. The walkback gives how
far it reached, which months and suppliers it touched. And the mill's own lot
details sheet - a PDF per lot, dropped in the month's intake folder like any
other file - gives the disposition, the weights as shipped, the bales and
units, where the lot is stored, and the furnish as the lab measured it rather
than as the lot list rounds it.

What none of them can know is written once in a profile: the producer, the
statement and disclaimer, the HS code, what each pulp group is botanically,
the source datasets. Drafted at `harp/reference/provenance.yaml` from the
September records - check it rather than trust it, because it goes to a
customer under NGIS's name.

A field nobody supplies is left out rather than written empty, and the run
says what it left out. The six shipping references the manual records carried
- sales order, invoice number, customer order, vessel, bill of lading,
customer marks - are on the shipping paperwork rather than in any file HARP
reads; add them to the profile per lot if a customer needs them.

The sorter recognises a lot details sheet by what its first page says, asked
only where a file has no column names to read. `pdfplumber` is an optional
dependency: without it a run works and says the sheet could not be read.

## 0.49.0 — a block is dated from when its mark arrived

234 registered blocks across the library carry no harvest end date, and every
one of them names a mark that arrives on a delivery with a date on it. A P1a
block exists because a mark arrived, so the arrival is evidence rather than
inference: the wood was cut by then, and an estimate anchored on it can only
err late.

- **a start and no end** (42): the end is put at the start plus the median
  run, and never later than the arrival.
- **neither date** (192): the end is the arrival itself, and the start is set
  back by the 90th percentile - those blocks are the ones detection missed,
  which means they were cut long enough ago to be untypical, so a wider
  window is likelier to hold the truth.

Both are marked estimated and say in their basis how they were placed. The
run is measured from the register's own dated harvests - 98 days at the
median across the library, 302 at the 90th - taking the month's own figure
where it has thirty to measure from and the library's where it does not. July
holds seventeen, and seventeen gives a 90th of 91 days where every other
month says 302.

An end we placed is excluded from that measurement. Its basis says "register"
too, and counting it would measure the run against dates derived from the
run: the figure would drift toward itself every time a month was rebuilt.

What this does not do is make the gap go away. The answer is the register
recording end dates, or the client saying when those blocks were cut. This is
the honest approximation in the meantime, and the labelling is what makes it
acceptable.

## 0.48.1 — each run walked on its own, gathered at the end

0.48.0 merged rows sharing a lot id into one lot. That was wrong, and looking
at what the rows are says why: they are production runs. SEN-289 is four runs
over nine days in January; COASTAL-2 is four rows from March to August.

Merged, a lot is anchored at its last run's finish and carries the whole
mass, so it reaches back about as far as the runs together did. That works by
arithmetic accident rather than by rule, and for COASTAL-2 it plainly fails -
no single anchor speaks for a lot made in March and in August.

So each row is walked on its own terms, from its own finish, covering its own
mass. The packages are then gathered by lot id, because the client holds one
receipt per lot and what the customer needs is every plot that could have fed
it. A plot reached by two runs is carried once, with the routes combined and
the closer species match kept.

The package records it: `batches`, `batch_adt` per run, the window spanning
them all, and a note in the file saying the lot was made in runs and this is
the union of them.

## 0.48.0 — rows sharing an identifier are one lot (superseded)

A lot is often written across several rows. SEN-289 is four runs in January,
each about 950 tonnes to the same customer. COAST-351A is two halves in May
with the same window and the same furnish. SAMW-34 is itself and Samw-34 in
July, 52 Adt and 4 Adt.

Apart, each row walked back on its own, covering only its own mass, and
produced its own package for one shipment. They are now read as one lot: the
mass adds, the window spans them all, the furnish is the weighted average,
and the identifier comes from the largest row.

Eleven lots across six months were split this way. Mass is conserved - July
reads 78 lots where it read 80, and the same 39,313 Adt.

One to watch: August's COASTAL-2 is four rows spanning March to August, so
merged it carries a five-month production window and its walkback reaches
back accordingly. That is what the rows say; it is worth asking the client
what that lot actually is.

## 0.47.4 — a folder per lot

Lot packages were written loose into the outbox, beside every month's run
folder. They now land in `data/outbox/lots/<lot>/`, with the walkback CSV in
`lots/` alongside them.

A lot is asked about as a lot, and the package is one file today but will not
stay that way.

## 0.47.3 — two lots, two files

Harmac's July list holds SAMW-34 and Samw-34: two lots, 52 Adt and 4 Adt,
differing only in case. Both packages were written as `lot-SAMW-34.geojson`,
and Windows treats those as one file. The second overwrote the first, so what
was left on disk was the 4 Adt lot under the 52 Adt lot's name - the right
file name, the wrong lot inside it, and nothing said so.

A colliding id is now numbered. The first keeps the id exactly as the client
wrote it; the second becomes `lot-Samw-34-2.geojson`.

Worth raising with the client separately: a lot list where two rows share an
identifier is a question about their data, not ours.

## 0.47.2 — the library is where the config says it is

`path: ../harp-library` resolved a level above the repo, and the shelf is
inside it. The GUI had shelved eight months; the CLI could not find one of
them. A lot fully covered by its deliveries came back as "no month 2026-07 in
the library", and two promoted months were reported as unreachable for
log-arrival plots.

Both configs now point at `./harp-library` and `./harp-quarantine`, which is
where the folders are, and a test refuses a path that climbs out of the repo.

## 0.47.1 — a month that contributes nothing says so

The first walkback against the real library read six months of an eight-month
intake. June was missing, and nothing said so.

The delivery record is found by name, and the test looked for the literal
"delivery". June's drop holds `deliveries.xlsx`, which does not contain it.
The month was skipped whole. It now looks for "deliver", which catches every
form the record has arrived in - `deliveries.xlsx`, `June 2026-NFP_Load_
Delivery_Summary`, `06-JUN-2026-CHIPS_NFP_Load_Delivery_Summary` - while
still excluding log arrivals, which are the same wood before it was chipped.

**And any month with no delivery record is now named.** A month that
contributes nothing looks exactly like a month that is not there, and the
walkback carries on either way - reaching further back for chips that should
have come from the month it skipped. A lot fed from June would have been
answered with May.

## 0.47.0 — the drop is sorted as the client exports it

August arrived in the form Harmac actually sends: four raw boom scale returns
and a LOADS export. Earlier months had carried a `Log_Marks` CSV made from
those by hand, so this had never come up.

All five landed as `unknown`. A scale return is four stacked tables in one
file and TIMBER_MARK sits in the second of them, so the first row of column
names never shows it. The month would have built with no log deliveries at
all - no marks arriving, no boom routed to a sort yard, no mill-scaled
species. In July that data placed 1,183 plots. Nothing would have failed; the
month would have come out quietly thinner.

The reader could always parse these files. `log_deliveries.looks_like()`
answers correctly for every one of them, and correctly declines a chip
delivery record, a lot list and a producer geodata file. The sorter simply
never asked it.

It asks now, once nothing else has matched - so the signature table still
rules on everything it already knows, and only a file destined to be unknown
gets the second look. The manual extraction step is gone.

## 0.46.5 — the strait is not a parallel

Checking the held country findings across the seven staged months found 155,
and 144 of them are the expected coastline artefact - the map puts them in
open water, a median of 462 m from shore. Eleven are not.

Eleven plots of WFP's ground at Neah Bay, declared Canadian while sitting
fifteen to nineteen kilometres inside Washington. 0.45.0 put the Juan de Fuca
boundary at a flat 48.29 N for everything west of 123.2 W, but at the western
entrance the Olympic Peninsula reaches north to Cape Flattery at 48.39, so the
boundary there runs near 48.50. The flat cutoff declared that corner of
Washington to be Canada.

The boundary now follows the strait, interpolated between five points from its
western entrance to Haro Strait. Checked against fourteen known places on both
shores, Cape Flattery and Carmanah Point among them.

This is the case the 2.1.2 suppression was never meant to cover: a plot inside
another country's polygon, at any distance. Worth remembering that the
suppression hid it, and only a deliberate check found it.

## 0.46.4 — and before the first validation

The last of the three. The validator reads a tuple as "invalid geometry type"
(1.2.1), and the month reached its first validation pass still carrying the
tuples shapely produced while splitting, buffering and repairing geometry.

They were real findings against geometry nobody could find anything wrong
with: writing the month to a file turns every tuple into an array, so the
file on disk looked correct while the log reported faults. April raised
twelve of them.

The month is converted once, at the door, and is JSON types from there on.

## 0.46.3 — one file per month, chosen rather than stumbled upon

A month staged again joined the last attempt instead of replacing it, so a
pending folder ended up holding last week's `-UNVALIDATED` file beside this
week's validated one. Two consequences, both quiet:

**promote refused a month that had been validated**, because it judged the
folder rather than the file it would shelve, and saw an UNVALIDATED name in
it.

**With --force it would have shelved the wrong one.** It took the first
`harvest-*.geojson` in directory order, and `-UNVALIDATED` sorts before
`-pending`.

Staging a month now clears the previous file first, and the file to shelve is
chosen - validated over unvalidated, pending over quarantined - rather than
taken in whatever order the filesystem offers. Anything else claiming to be
the month is removed on the way to the shelf, so there is never a question
about which one was declared from.

## 0.46.2 — and comes back as JSON types

0.46.1 fixed one direction. The cleaner builds geometry through shapely too,
so every polygon it converted to a point came back with tuple coordinates,
and the next validation pass reported all of them as "invalid point shape" -
252 of them in February. The month then cleaned again to no purpose. It took
three passes instead of one, each stripping vertices it did not need to.

## 0.46.1 — geometry reaches the cleaner as JSON types

The first month cleaned inside HARP rather than from a file on disk failed at
"Feature 122: 'coordinates' must be a list, got tuple". Shapely hands back
coordinates as tuples and several stages build geometry through it; writing
the month to a file hid that, because JSON has only one kind of sequence.
The collection is now converted before it is handed over.

## 0.46.0 — validation configured as it is actually run

The library's validate-and-clean cycle had every cleaning option off and the
country fixed at CA, so a month run through it would find the same problems,
fix none of them, and land in quarantine. Every month so far has been cleaned
by hand outside HARP instead.

The settings settled against January are now the defaults, in both configs
and in the code:

- **holes filled**, threshold 99,999 m². They are real, but EUDR wants solid
  polygons and TRACES NT fills them anyway; better it happens here and is
  recorded. The largest seen is 3.8 ha.
- **exact duplicate geometry removed** - a producer exporting blocks that
  share constituent polygons.
- **degenerate slivers purged, not converted** - artefacts of geometry
  repair; converting them would declare them as plots.
- **polygons under 4 ha to points**, the EUDR convention.
- properties cleaned, coordinates padded, proximate vertices removed.

**`country_iso2` is null rather than CA.** It is only a submission-level
fallback, and each plot's own ProducerCountry wins - which HARP now takes
from the plot's own coordinates. Fixed at CA it declared every Washington
plot Canadian.

**Findings can be held rather than enforced** - `suppress`, set to 2.1.2 and
2.1.5. A held finding is still reported and still counted; it just does not
send a month to quarantine. Held, not hidden: a suppressed finding nobody
sees is a rule quietly turned off.

For live months rather than the historical backfill, 2.1.2 comes out of that
list. The reasoning is in the config beside it.

## 0.45.2 — a detection inside a declared area is the same harvest

A producer's declared area is finished and taken at their word. A detection
falling inside one is that same ground found a second time, placed by
whichever search area it happened to land in - and often named for a
different supplier: January declared pieces of Mosaic's ground a second time
under Comox Valley Shakes and Coastland.

The weaker claim is dropped, on the same reasoning as the tier rule beside
it: knowing a harvest sits in an area its producer declared places it more
tightly than a district can.

Half of the detection must be inside to count. Of January's eight detections
touching a declared area, six are half or more inside and go; two extend well
beyond it, at 31% and 19%, and stay - dropping those would throw away real
ground the declared area does not cover.

Declared areas themselves are untouched, and anything resolved from an
identifier still passes through without competing.

## 0.45.1 — ProductionPlace is unique across a submission

A timber mark names a harvest, and one harvest can hold several cut blocks,
so the mark alone repeated: January had 28 marks shared by 145 features, one
of them used fifteen times, and validation raised 174 duplicates. A value
naming fifteen plots identifies none of them.

Repeats are numbered in the order they appear - `A82'-0001` and so on. A
value used once is left exactly as it is, so the common case still reads as
the bare mark. The suffix is `-0001` rather than `_001` because eudr_clean
strips a trailing underscore-number before numbering exploded parts, and
would undo it.

## 0.45.x — the ground decides the country

Validation on a real month found 39 plots declared in the wrong country.
They were not border-precision cases: a median of 54 kilometres inside
Washington, the furthest 80, and not one within a kilometre of the line.

**The country came from the supplier's registered jurisdiction.** Alta Forest
Products mills at Morton, Washington and is registered as "BRITISH COLUMBIA",
so every detection in its search area was declared Canadian. Where a plot is
is a fact about the plot, not about the company that sold it: the country now
comes from the plot's own coordinates. A producer's own file still wins - they
know where they cut, and their areas are declared rather than found.

**And the geometry test itself was wrong twice**, in ways that only showed up
once it was being relied on:

- Vancouver Island reaches down to about 48.3 N, below the 49th parallel, so
  Mosaic's blocks near Port Renfrew read as Washington. The boundary through
  Juan de Fuca Strait is now used beneath the 49th.
- The Alaska panhandle reaches south to 54.7 N and lies west of a boundary
  that swings inland going north, so Viking Lumber's ground at Klawock read
  as British Columbia. The panhandle is now recognised.

Checked against twenty-one known places. Calgary still reads BC and Portland
WA, both a hair off on a province or state line - neither changes a country,
and both predate this.

For January this moves 36 plots to the United States and leaves one flagged
plot, at Comox, which our own test puts firmly in British Columbia - the
checker's coastline, not ours.

## 0.44.6 — a detection's country comes from its own ground

Weyerhaeuser is registered as "BRITISH COLUMBIA, WASHINGTON". A supplier
spanning two countries has no single answer, so the country was left empty
rather than guessed - and 93 of June's detections went out with no
`ProducerCountry`, which EUDR requires.

But a detection is not the supplier. It is a piece of ground, and we have its
coordinates. Where the supplier is ambiguous and the feature is not, the
feature answers - through the same coarse test a producer's declared areas
already use. June's 93 are Washington, and read US. No feature that already
had a country changed.

A feature with an ambiguous supplier and no geometry still goes out with the
field omitted, as before.

## 0.44.5 — batch files are cleaned up

A batched month left twenty-one files of about two megabytes each - forty a
month, for nothing. Every part of them is in the union beside them, which is
kept, so any of them rebuilds from it. They are removed once they have been
answered.

The raw responses stay. Those are the service's own answers and cannot be
rebuilt. So does a batch whose job failed, which is the one somebody will
want to look at.

## 0.44.4 — the join back, resumed

`harp enrich` - which `harp detect` hands to - had the same two faults as
`harp detect` did: it looked for the areas under the older flat filenames, so
it reported "none found" for all three and joined a month's detections to
nothing, and it filtered them to the bare month, discarding every detection
from the earlier part of the window the submission had asked for - 493 of
1,023 in one case.

It now reads the month's run folder and uses the run's window.

**One thing it still cannot do:** rank candidate producers by tonnage, which
needs the delivery record. It says so rather than leaving it to be noticed.
`harp run --month` produces a ranked month.

## 0.44.3 — the configured batch size reaches every submitter

`harp detect` called the detection API without passing the limit, so it used
the built-in default and a limit set in config had no effect on the very
command that needed it. All three submitters - the run, `harp detect` and the
dating probe - now take it from one helper, and a test holds them to it.

## 0.44.2 — batches of 2 MB

39.8 MB was refused with HTTP 413; 25 MB and 10 MB were both accepted and
then failed inside the service, on its own connection to BigQuery. The two
months that have gone through were 1.3 and 1.5 MB. `max_submit_mb` is set to
2 in both configs.

If 2 MB also fails it is not size, and the next thing to try is thinning the
geometry before submission - a search area is crude by nature and carries far
more vertices than it needs.

## 0.44.1 — resuming a detection, and a smaller batch

**`harp detect --month` could not find a run's output.** It looked for
`outbox/tenure-blocks-*.geojson`, the flat names of an older layout; a run
writes into `outbox/2026-03_run-100314/1-resolved/`. Resuming a failed
detection said there was nothing to submit. It now looks in the month's run
folders first, newest, and falls back to the flat names.

**And it searched the wrong window.** `--month 2026-03` took March alone,
where the run it was resuming used January to March. It uses the run's window
now.

**Batches are 10 MB rather than 25.** A 25 MB batch was accepted and the job
behind it failed. More, smaller jobs cost only time.

## Documentation, as of 21 September 2026

`docs/HARP_Design_v1_2_0.md` and `docs/HPA1_Decisions_Log_v1_7.md`, with the
README and the reference data README beside them.

The design document gained section 3N - the pulp groups and the delivery link,
which together are what a lot is matched on - and its sections on the lot
walkback, what arrived, log deliveries, harvest dates, species, gaps, search
areas, reference data and the output fields were brought up to date. The
baseline carries January to July's real supply split, and the open questions
list what the client has still to confirm.

The README's monthly workflow had been assembled out of order - 1, 2, 3, 3b,
4, 5, 6, 6b, then 1b, 3b again, 3c, 7b, 7c, 7d, 6b again, 7 - and is rewritten
as the sixteen steps a run actually takes, in order.

The barge figure in the 0.41 notes is corrected: 136,076 BDT and 24%, not
about 160,000 and thirty per cent.

## 0.43.1 — one walkback, and the library reachable at last

**The desktop window had its own copy of the walkback**, and it fell behind
every change: it matched plots by the named supplier only and read a single
delivery file, so it missed candidates, toll chippers' pool blocks and
log-arrival plots, and called large lots short. The geometry pull and the
delivery reading now live in `lots.py`, and `harp lot` and the window both
call them, so the two cannot drift apart again.

**`harp lot` could never reach the intake library.** It demanded a single
delivery file before anything else, and given a drop folder took that one
month's record - so every walkback ran through one month, and the
multi-month reading added in 0.35 was never used. It now takes a named file,
then the intake library, then the drop's own record. The window has a switch
for the same, on by default, since its delivery field is filled from
whichever drop was picked.

**Days back is measured from the lot's finish**, where the walk starts. It was
measured from the start, and came out negative inside the production window.

## 0.43.x — every plot knows which chip deliveries it can enter through

A lot's walkback arrives holding chip deliveries and asks the library which
plots came in through them. The plots said only who harvested them. For
sawmill chips that is the same supplier; for toll-chipped fibre the delivery's
supplier is the chipper - DCT, Mid Island - and the plots were labelled with
Mosaic or the log seller. A DCT walkback walked straight past Mosaic's areas
and the cut blocks its logs came from, and took DCT's own district instead.
And a small mill sharing a district with a bigger one was only ever a
candidate on its plots, never the named owner, so a walkback that checked the
name found nothing for it.

**Every plot now carries `harp_delivery_suppliers`** - the chip deliveries it
can enter through - and `harp_delivery_basis`, what that rests on. A search
area is reached through its own supplier; a pool block through its chipper;
a log-arrival block or parcel through the chipper its mark went to - by the
boom's sort yard, then the register's routing, then the supplier's usual
chipper; a producer's declared area through the producer's usual chipper.
A mark with no route at all is linked to every toll chipper that delivered
that month, so it stays traceable from any of them.

**A detection takes the union across every area it falls in** - the named
owner and every candidate. The name on the plot is unchanged.

**The walkback matches on that list**, and for log-arrival and declared plots
also reads the two months before, since logs are chipped after they arrive.
Months built before the list existed walk back as they did.

**Sort yards are configured** - `chipper_yards`, `DCT: CLM, CLN, JDR` - taken as
DCT's pending the client's confirmation.

**Search areas only for merchant suppliers who delivered that month.** They were
built for everyone in the standing register, which put 144 plots into January
for four suppliers who delivered nothing all year. Pure toll chippers get none
either: their fibre is the client's logs, traced through the pool, and a
district round the chipper would be a false origin.

**Pool blocks carry their chipper as a field**, and de-duplication keeps every
chipper a block came through - S&R and Coastland's chipper share a fallback
pool, and merging the two copies kept only one link.

**And `harp` commands that look for an unshelved month no longer crash** on a
missing import.

## 0.42 — not released

A circuit breaker for tenure register outages, built and then withdrawn. The
number is left unused so the history reads straight.

## 0.41.2 — April and July were never short

The two months delivered as CSV mix two forms of date in one column -
`4/1/2026` and `4/2/2026 1:35:00 PM`. Parsed as a column, pandas settles on
the first row's form and turns every row in the other into a blank date, and
a load with no date is skipped. April lost 1,700 of its 2,531 loads and July
900 of 2,539.

That was read as a partial export and the client was asked for the proper
files. The files were complete. Each date is now read on its own, and every
month reads in full: 79,000 to 86,000 BDT and 41 to 45 sources, all alike.

## 0.41.x — barges, and about a quarter of the fibre

**Barge deliveries record their tonnage as VU, with the BDT column blank.**
HARP read BDT and nothing else, so every barge counted as nothing: 136,076
BDT from January to July, 24% of the client's fibre. (First given as about
160,000 BDT and thirty per cent, using per-species densities, before the
client's single factor was confirmed.) Month tonnages and supply splits were
short by that much, the suppliers who deliver only by barge ranked at zero
when candidates were named, and none of their fibre could reach a lot.

VU is volumetric - one VU is 2.039 cubic metres of chips, the client's
figure, and the record agrees at 0.490 VU per cubic metre for every species.
A barge's BDT is now taken through the client's own chain: VU to cubic
metres, cubic metres to bone-dry units at 3.375, units to tonnes at 1.0886 -
0.658 BDT per VU, one figure for every species as the client applies it.
Each such load is marked `derived`. A load with neither BDT nor VU stays in
the month at no mass.

January went from 64,383 to 82,260 BDT.

**S&R's barges are the client's own logs, chipped** - 0.41.1. The register
classes them as yard receipts, which is right, but S&R was not on the toll
chipper list, so they fell to "own yard" and were left unresolved: 11,600 BDT
in January. S&R is now a toll chipper.

The register routes no log marks to S&R, so a toll chipper with nothing
routed to it takes as its pool the log purchases routed to no other chipper.
Looser than a real routing, but real registered ground rather than none, and
a pool is already P2a. Coastland's custom chipping picks up the same fallback
for the same reason. A supplier's name sitting in the identifier column -
INTERFOR, TIMBERSALE - is never taken as a mark: a BC timber mark is at most
six characters.

That pool is thin - four marks in January for 11,600 BDT. Which logs went to
S&R is the question that would tighten it.

## 0.40.x — one species taxonomy, and the walkback matching by species

**The lot walkback had never matched by species.** It read each delivery for
three pulp-group columns - DFIR, HEMBAL, RCEDAR - and the delivery records
have none of them. They carry one scale code per load. Every load was
therefore unsplit, and an unsplit load counts against every species at once:
lots were satisfied on total mass, with species doing nothing. Each load's
code now goes through a crosswalk to its pulp group. A 96% cedar lot now
reaches back through a hundred and twenty loads to find enough cedar, where
it used to stop at the first mass that covered it.

**One crosswalk for the whole chain.** Species was written four ways - pulp
groups on the lot list, scale codes on deliveries and log returns, common
names and genera in the library. `harp/reference/species_groups.csv` maps
each to the mill's three piles, by scale code first, then genus, then a word
in the name, then the fir pile, where the mill puts the mix. The true firs
are Abies, which is balsam, and go to HEMBAL; Douglas-fir does not.

**Botany and piles are kept apart.** What a tree is decides its HS code; which
pile the mill puts it in decides its pulp group. Whitewood is declared as
hemlock and walks back as fir.

**Every library feature carries its pulp group split** - `harp_pulp_groups`
and `harp_pulp_group_dominant` - so a lookback can hold a lot's split against
the geometry directly.

**Every feature a lot pulls is scored against the lot's species** - 0.40.1.
`harp_lot_species_match` is the overlap of the two splits across the three
pulp groups, a hundred for the same mix and nought for none of it, and the
features in each lot's file come out best match first. It annotates rather
than filters: most species comes from a raster that is right about
eighty-six times in a hundred, and a harvest area is a mix, so dropping by
species would throw away real origins.

**A blank BDT no longer poisons the walkback.** It arrived as NaN, `NaN or 0`
is still NaN, and it slipped past the check and turned every total it touched
into NaN.

The first fix for that dropped the load, which took eight real sources out
of January - Delta Cedar, S&R and Cipa all deliver loads that are never
weighed. 0.40.2 keeps an unweighed load as a delivery at zero mass: its
source stays in the month, and the walkback passes over it because it has
nothing to count.

## 0.39.x — species from the scale, and logs dated by their arrival

**Species scaled at the mill.** Every log in a scale return carries a species
code, and the load export carries one per load. That is what arrived, where
the national rasters are a model of what was standing - right about
eighty-six times in a hundred. A mark's species is now taken from its logs,
weighted by scaled volume, or by load count where a record has no volume,
and used ahead of the raster for any feature under that mark.

Scale codes are named only where their meaning is certain; an unknown code is
kept out of the mix and reported rather than named by guesswork, since a
wrong genus would put the wrong HS code on the declaration. `HB`
(hemlock-balsam), `WH` (whitewood) and `PI` (pine) were confirmed in 0.39.1.
The first two are groups, filed under hemlock as the larger part.

**The raster no longer overwrites stated species.** The species stage read
every feature the raster covered, so a producer's declared species survived
only where the raster returned nothing. Anything stated by a producer or
scaled at the mill is now left alone.

**And each log is dated by its boom's arrival.** Every log row carries the date
its boom was assembled in the water, and the reader matched that instead of
the boom's arrival - one boom was created on 22 January and arrived on 4
March, and its logs were filed under January. Each log now takes its date
from its own boom, looked up by name.

## 0.38.x — the register's own harvest dates

The first month run with log delivery records produced 53 blocks at P1a - the
first ever - and 52 of them had their harvest dates estimated from
neighbours. That pushed the month to 18% estimated, over the threshold.

**The register had the dates all along.** `DISTURBANCE_START_DATE` and
`DISTURBANCE_END_DATE` were fetched with every block and stripped by the
schema filter one step later. They are now carried through and used first:
the register records that a block was cut, where a detection only observes
that something changed.

**And a registered block with no date anywhere is no longer estimated.** A log
delivered in January was often cut well before the two-month window, which is
why detection found nothing. Neighbour dates come from this month's
detections and describe fresh harvest, so borrowing one gave an old block a
confident wrong date. It is left undated now, and its basis says why.

**Only detections lend their dates.** Estimation assumed every donor's date was
a detection bracket and shifted it a month to recover the observation. A
register or producer date is not bracketed, and can describe a harvest long
before the window.

A register start with no end is kept with the end left open rather than
invented - a harvest still in progress, or one whose completion was never
entered.

## 0.37.x — a log file taken for a supplier register

The combined monthly log files are headed `Timber Mark` and carry a `Supplier`
column. The sorter matches column names exactly: it wanted `TIMBER_MARK`, did
not find it, and fell through to the next thing the file resembled - the
supplier register, whose signature is a `Supplier` column.

So the log file replaced the real register for the whole run. No log marks
were read, the register reported that nobody needed a search area, none were
built, and the detection submission ballooned to 14 MB because nothing
dissolved the tenure blocks into districts. The desktop window made it worse
by auto-filling the file into the register field, since the sorter said that
is what it was.

The log signature now also matches `Timber Mark`, and a file with any timber
mark column is ruled out as a register rather than relying on every spelling
being caught first.

## 0.37.x — a year of log purchases reads

Nine months of log purchase records arrived: twenty-five scale returns, two
load exports, and a master list of every timber mark bought in 2026.

**Twenty-four of twenty-seven files read with no change at all.** The scale
returns are one format despite nine different boom prefixes.

**The load export needed two things.** It calls the mark `UNITID` - the same
field the supply register uses for an identifier - and it carries a row of
column labels under the header whose values would otherwise be read as a
mark. Both are now handled.

**It carries no volume**, which is correct rather than a failed read: it is a
list of which marks arrived and when, which is the half that matters. The run
says so rather than reporting a zero.

**103 distinct marks across the year**, against fourteen in the supply
register - so this is most of what was missing.

## 0.36.x — the version is stated once and checked

The README now states the version at the top. It lives in three places -
the package, `pyproject.toml` and the README - and a test asserts they agree,
because a README that states a version is only useful if it is the right one.

## Documentation, as of 11 September 2026

`docs/HARP_Design_v1_1_0.md` and `docs/HPA1_Decisions_Log_v1_6.md`, with the
README beside them. All three describe what HARP does now, after four clean
monthly runs.

The design document gained the detection window, one-feature-per-detection,
log delivery records, the monthly input library, and the corrections to
ProductionPlace and the lot walkback. Its section letters were also put back
into reading order, having drifted through successive insertions.

## 0.35.x — the intake library, and three lot walkback faults

**The monthly input library gets the layout the cloud deployment specifies:**

    <intake>/YYYY-MM/<submission-id>/

`paths.intake` in config, `./data/intake/monthly` locally and a `gs://` path
in the cloud, with nothing else changing. The submission id is for
corrections: a month arrives as -001, and a corrected month arrives as -002
with the original left exactly as it was processed. The latest is used unless
one is named with `--submission`.

### Three faults in the walkback

**It walked back from when a lot started.** A lot can run for weeks - one ran
for seventy days - and fibre arriving partway through went into it. Starting
from the beginning excluded everything delivered during production. It now
walks back from when the lot finished.

**It read one delivery record.** Walking back from the finish date until the
mass is covered can reach through several months, and with one file a large
lot came back short - not because it was, but because the record was not
there. It now reads across the intake library.

**And it reversed a list that was no longer in date order.** One delivery
record is in date order and reversing it walked backwards correctly; a pool
of several months is in whatever order the months were read, and reversing
that walked forwards from the oldest. Every lot came back satisfied from the
start of the year, with identical delivery counts - which is what made it
visible. It sorts before it walks now.

**A CSV delivery record is also readable**, which two months of the year
needed.

Log delivery records are deliberately not read here. Those logs are the same
wood that arrives later as chips, and counting both would satisfy a lot twice
over.

## 0.34.x — log deliveries

The chip delivery record says how much fibre arrived. It does not say which
harvest it came from, because a chip carries no mark - which is why most of a
month resolves to a search area.

A log delivery record says the other half: **which marks arrived, and when**.
A mark on a real arrival names a specific harvest, so these resolve to a cut
block and are finished. The first such file carried nine marks, four of which
were not in the supply register at all.

**Two records of two different things, and neither replaces the other.** Log
arrivals never enter the tonnage arithmetic: those logs are chipped elsewhere
and arrive again later as chips, and counting both would count the same wood
twice. Their volume is cubic metres of log against bone-dry tonnes of chip,
carried as stated rather than converted - the factor varies by species and
moisture, and a wrong one is worse than two units side by side.

**More than one format will arrive**, because some suppliers export a scale
return from their system and others will send a spreadsheet somebody typed.
The reader looks for the three facts - which mark, when it came, how much -
rather than the layout, and a new supplier's spelling is a line in a table
rather than a new reader. Tested against both shapes.

**And DCT Chambers was 300 km inland.** The mill file had matched the
company's head office in Vernon rather than the operation the register's own
routing names, so DCT's chip deliveries were searching the Okanagan for
harvest that came off Vancouver Island. Now Ladysmith.

## 0.33.x — the four fields identify something

Validation on a real month reported 2,485 duplicate ProductionPlace, 440
missing, and 291 missing ProducerName. All three had the same root: the fields
described the area a detection was found in rather than the detection.

**ProductionPlace now identifies one harvest.** A timber mark is used as it
stands - it already names a specific cut. Everything else is built from where
it is and which harvest it is: `DCR-202605-0007`, the seventh harvest found in
that district that month. The district name stays on `harp_key_name`.

A field meant to identify a place that names the same place two thousand times
identifies nothing.

**And a bare supplier code is now named rather than left blank.** The client
buys under codes it has not explained - COS, RYK, WWW - each carrying real
tonnage, and every detection in their search areas inherited an empty
producer.

    Supplier RYK (name not provided by the client)

Better than blank and much better than "Unknown": it says precisely what is
missing and who can supply it, and it keeps the gap countable. A real name
still wins wherever there is one.

## 0.32.x — one feature per detection, with the uncertainty on it

**And one tier per detection.** A detection inside a registered cut block is
usually inside somebody's district as well, and both were emitted: the same
ground appearing twice, once as a harvest attributable to the tenure holder
and once as an inferred find in a district, sometimes naming two different
suppliers.

The weaker claim adds nothing - knowing a harvest sits in a registered block
already places it more tightly than a district can - so a detection now
appears once, under the strongest area that contained it. On one real month
that was 421 features, and more to the point it stops the file contradicting
itself.

Things resolved from an identifier pass through untouched. They are not
detections and do not compete: two registered blocks can legitimately share a
boundary.


A detection can fall inside several suppliers' search areas at once - two
sawmills in one natural resource district, and nothing says which of them cut
that patch. The pipeline emitted a copy per area, which quadrupled a month:
**3,254 detections became 14,348 features**, most of them the same polygon
under different names.

**One feature now, and the uncertainty recorded rather than removed.** Where
one area contains a detection, its supplier is named as before. Where several
do:

    ProducerName              Sierra Pacific Industries
    harp_producer_source      the largest of 4 candidate(s) by this month's
                              delivered tonnage - not established as the
                              producer of this area
    harp_producer_candidates  Sierra Pacific 7,512 BDT; Willis 5,660;
                              Manke 4,652; Aspen 1,991
    harp_producer_count       4

The candidate fields are absent where one supplier's area contained it and no
judgement was needed, so a reader can tell the firm rows from the ranked ones
at a glance.

**The alternative considered was keeping one at random.** That replaces "we do
not know which of these four" with "it was this one" - which looks certain and
is wrong most of the time. Ranking by tonnage is also a guess, but it is a
stated guess with its reasoning attached and its alternatives beside it.

**And declared areas now take their jurisdiction from their geometry.** They
arrived with none, so the EUDR country field fell back to whatever the config
said - right for a BC producer by luck, wrong the first time a US one
declares.

## 0.31.x — the window reaches back, and the delivery path actually runs

**The prefetch was looking at the wrong half of the month.** It covered the
delivered sources and not the pooled ones - and in a chip-heavy month most of
a delivered source's identifier is a mill town name that was never going to
match a timber mark. The marks that matter are the pooled ones, the logs sent
out for chipping, and 131 of those were being looked up one at a time.

It now takes both sets.

**And a prefetch batch had no fallback to WFS.** `attributes()` fell through
when the REST service failed; the batch path did not, so a REST outage made
every batch fail and the whole thing degrade to one query per identifier -
paying in full the cost the prefetch exists to avoid, with the fallback
sitting unused one function away.


**Detection now searches the two months before the declared month as well as
the month itself.** A chip delivered in May came from a log cut before May -
felled, hauled, chipped, delivered - so searching only May found harvest that
had not been delivered yet and missed the harvest that fed the month. Wrong
ground twice over.

The window ends at the month's end rather than shifting wholesale, because
some of what a month delivers really was cut within it. `lag_months` in
config; two is a working assumption about turnaround rather than a
measurement, and if a month's detections cluster at the start of its window
it is too short.

The desktop window now asks which month to declare and how far back to look,
and shows the window that follows - it no longer takes a start and an end,
which was a way to declare for a period nobody asked about. It calls the same
`_window` the run uses, so what it shows is what will be searched.

**And the delivery-driven month had never actually run.** Two mistakes in the
same block - a module used without being imported, and a variable used before
it existed - meant every month fell back to resolving the whole register. The
handler caught both alongside genuine file problems and reported "could not
read the delivery record", which sounded like the client's fault.

Both fixed. The handler now lets a programming mistake through rather than
dressing it as bad input, and a real fallback says plainly that the month
will be far larger than it should be.

Found by a review, not by us. There are tests now that exercise the path
rather than its parts: removing the import fails them.

## 0.30.x — documentation brought up to date

The design document reaches 1.0.0 and gains two sections: what arrived and
what kind it is, and supplier declarations. The decisions log reaches 1.5 with
the three decisions of the last two days and six corrections. The README gains
the delivery-driven month, declarations, `harp supply`, and what happens when
a register is unavailable.

No code changed.

## 0.29.x — what a read through the whole codebase turned up

**The EUDR lamp never lit.** Declared in the desktop window, the stage ran,
and nothing signalled it - so it sat grey through every run, reading as a
stage that had not happened.

**The toll-chipper pool swallowed its failures.** Any exception per record
was caught and skipped with no count, so a register that stopped answering
could take every pooled identifier with it and the run would report "0 added"
without a reason. The main resolve loop already counted and named its
failures; this path had not been given the same treatment.

**Three constants had two copies each.** `BRACKET_DAYS` in both the dates and
gaps stages, along with two different implementations of `bracket()`;
`MIN_SHARE` in gaps and species; `POINT_AREA_HA` in normalise and species.

That matters more than tidiness. The point of filling a gap is that an
estimated value reads exactly like an observed one - and two copies of the
number applying it is how that quietly stops being true. Each now has one
definition and the others import it.

**Features dropped from the union in silence** are now counted. A geometry
that cannot be read is a smaller submission than intended, and a smaller
submission finds less, which looks like a quiet month rather than a fault.
The same for detections that cannot be read - each is harvest that will be
attributed to nobody.

**And the district lookup could not tell an outage from a missing district.**
It tries three field names because the code lives in a different one
depending on the layer; if all three fail nothing was actually asked, and
returning "no such district" would build a search area on a hole. It raises
now.

**The completion rule stays out of `harp run`, and the config says why.** It
requires disturbance start and end dates that the register barely populates -
filtering 3,339 blocks to since-2024 left fifteen - so applying it to a month
would drop most of it. Detection answers the same question with evidence
rather than a null field.

## 0.29.x — a second door to the tenure register

The ArcGIS REST service went down for a day and took every run with it. The
same feature class is published as WFS on a different host, and it answered
throughout - identical fields, identical records. `GR2106` gives `A94731`,
`BLK227` and Cape Mudge Forestry either way.

REST is tried first; WFS is tried when REST fails outright. A run no longer
depends on one server being up.

**The distinction that matters is preserved.** An outage must never read as
"no such record" - a blip on the first rung once demoted a cut block to a
district envelope, which is a wrong answer wearing the shape of a right one.
So the fallback is tried before concluding anything, and if both doors are
shut the run says so.

## 0.29.x — supplier declarations, whatever shape they arrive in

Two suppliers declare where their wood came from and neither does it the same
way. Mosaic exports GeoJSON with the boundary in it. Willis prints a table of
Washington permit numbers and scans it.

**Both are the same act**, so there is now one roof - `harp/declarations.py` -
and a new supplier's format is a reader underneath it rather than a new path
through the pipeline.

| | | |
|---|---|---|
| geometry | taken at their word | P1d, finished |
| identifiers | resolved in a public register | P2a, searched |

**A scan is read by OCR, and nothing about it has to be trusted.** A permit
that misreads will not resolve in the register; one that resolves is right.
Read by word position rather than as text, because tesseract reads a printed
table column by column otherwise. All twenty-one rows of one real declaration
came out clean.

**`harp/sources/fpars.py`** resolves a Washington Forest Practices permit to
the units it covers. Eighteen of twenty-one permits on one declaration
resolved, to fifty-four units, every one carrying an area.

**One layer, not eight.** The service publishes the same features under eight
filters, and querying all of them returned eighteen permits as two hundred and
eighteen rows. `FPA - All Harvest by Classification` carries every polygon the
others do. `Not Digitized` is not read at all - it records applications the
state has no boundary for, which is worth knowing and is not a harvest area.

**Why P2a rather than P1a.** A permit covers several approved units and the
supplier named the permit, not which unit fed a delivery. Real register
geometry, more than they cut for us, narrowed by detection - which is what
P2a means.

## 0.28.x — the month is what arrived

**The pipeline used to take its work from the supply source register.** A July
run resolved 217 identifiers to declare a month in which 41 sources delivered.
The register is a master list of everything the client might buy from; 159 of
its 279 rows are log purchases that arrive back later as chips under an
entirely different source.

**The month now comes from the delivery record**, and the register is a lookup
for what each delivered source is. Without a delivery record the old
behaviour stands, and says so.

### Four kinds of arrival

`ORIGIN_TYPE` says which, and by mass rather than by count they are not
close to equal. Across 2026 to date:

| | | |
|---|---|---|
| merchant residual | 304,547 BDT | 71% |
| toll chipped | 121,092 BDT | 28% |
| own yard | 4,892 BDT | 1% |
| trade | 103 BDT | 0% |

**Seventy-one percent is residual chips bought from a sawmill.** No timber
mark exists to be asked for - the logs were the sawmill's own purchase. A
search area is the honest ceiling, and a run now says so in tonnes rather
than leaving it to be inferred from a feature count.

**Twenty-eight percent was chipped under toll from the client's own logs.**
Those marks are already in the register: the register records where each log
purchase was sent, and a chip receipt from DCT or Mid Island now resolves to
the pool of blocks routed there as a P2a search area, narrowed by detection
to the window. The same treatment a supplier's own tenure already gets.

**Own yard material is no longer resolved at all.** It arrived, but it did not
come from a forest this month, and declaring it double counted the wood that
did.

### The join that was being thrown away

`harp_source_id` was set at assembly and dropped by the schema filter one step
later. It is kept now, which means a lot walkback selects geometry by the
deliveries it identified rather than by supplier - a supplier can deliver from
several sources and only some of them fed a given lot.

`harp supply` reports what arrived and how much of it can be placed, without
making a single query.

## 0.27.x — the reference data ships with the package

The supplier alias table, mill locations and stated operating areas now live
in `harp/reference/` rather than being pointed at by hand.

They are ours rather than the client's - a few hundred rows of decisions made
once and reviewed since - and requiring somebody to select them is how a run
quietly loses its mill locations and builds a month of mill-buffer search
areas without saying why.

**A local copy still wins.** The order is: an explicit path, then
`sources.reference.path`, then `data/registry` in the working folder, then the
packaged copy. A file somebody is editing locally keeps being used.

A run now lists all three and their row counts before it resolves anything,
and the Setup tab shows them alongside the libraries.

## 0.26.x — a run that says when the register stopped answering

*Revised after the register went down and made the first version of this
worse rather than better.*

**What went wrong.** BCGW's backend stopped serving queries - a bare
`where=1=1&returnCountOnly=true` failed from a browser, on two different
layers - and a run made during it resolved almost nothing. The first attempt
at this then halved each failed batch and halved again, retrying every piece
three times with backoff, which turned a five-minute outage into hours of
silent waiting. The outage was not ours; the freeze was.

**Probe, batch, fall back once.** A single identifier is tried before
committing: if it fails the field is abandoned in one request. A batch that
fails afterwards is asked identifier by identifier - once, not recursively -
which is what the ladder would have done anyway.

**The retry discriminates.** A 429, a timeout, or a server-side error is
worth trying again; a 400 is not, and retrying it three times with backoff
costs ninety seconds to learn what the first attempt already said.

**And lookups are cached between runs.** A week for a hit, two days for a
miss, in the store HBS already uses. The point is not speed: on the day the
register went down every source resolved to nothing and the whole run was
wasted. Now a re-run only asks about what it has not already got. A service
error is never cached - that would make an outage permanent.

Three changes, after a month where the BC register stopped answering partway
through and 190 of 221 sources resolved to nothing. Every failure was handled
correctly per source, so the run finished looking healthy and produced a month
that was mostly noise.

**It says so now.** Above 10% of sources failing on a service call rather than
on their data, the run shouts - and it compares the unresolved count against
the previous run, because 107 becoming 212 is more informative than either
number alone.

**A failed request is retried before it is believed.** Three attempts, two
then eight then twenty seconds. A rate-limited request answers perfectly well
half a minute later, and trying once cost a month.

**And it asks far less often.** The ladder used to make one request per
identifier per rung - 663 sequential requests for 221 identifiers, nothing
cached between runs, which is what got it throttled. A prefetch now asks in
batches of two hundred: **six requests instead of 663.** A field whose
prefetch failed still falls through to a live query, because an incomplete
index would read a question nobody asked as a miss.

## 0.25.x — filling the gaps, and a run that survives a flaky register

**One source no longer ends a month.** A transient FTEN failure at source 175
of 221 killed a whole run and lost the 174 that had already resolved. The
geometry fetch inside `_hit` was the one unguarded call - every rung above
already treated a service error as a rung that did not answer.

Now a source that raises is recorded as unresolved and the run carries on,
with the failures listed at the end and a note that they are worth re-running.
A source whose register answered but whose geometry did not keeps its tier and
attributes; only the shape is missing, and `geometry_error` says so.

## 0.25.x — filling the gaps

A stage that estimates what the detection service and the species rasters
could not answer, from the nearest features that could. About 7% of features
get no date and under 1% no species.

**On, and part of the pipeline rather than an option.** A deliverable with
blank fields is not a deliverable, and the services leave a few percent
unanswered every month.

Above 15% of features the run says so loudly and the stage goes amber. A month
where one feature in six had to be estimated is not a month with a few gaps -
it is one where something upstream did not answer, and the number is there so
nobody has to notice it themselves.

Every filled feature is marked on `harp_estimated` and its basis says so, in
the same field the real values use. `Estimated` is carried into the delivered
view, so a file containing estimates can be told from one that does not after
the `harp_` fields are stripped.

`harp gaps` fills an existing month without running everything else.

Also: `is_us` read `harp_jurisdiction` and `ProducerCountry` as one field.
They disagree about CA - California in the first, Canada in the second - so a
feature with no jurisdiction and a Canadian country went to the US raster.

## 0.24.x — species

What was growing on each harvest area, from the Canadian annual species raster
and the US forest type raster, read through Earth Engine after the month is
assembled.

Four fields on every feature, and a `Species` array in the delivered view. On
by default; a run without Earth Engine reachable says so and carries on.

The two rasters are not like for like - Canada classifies species per pixel,
TreeMap classifies forest type - and the design document says so, because the
percentages do not mean the same thing on each side of the border.

`harp species` re-reads an existing month without running everything else.

## 0.23.x — harvest dates, and a jurisdiction fix

`HarvestStartDate` and `HarvestEndDate` on every feature that can carry them,
bracketed a month either side of a detection, with `harp_harvest_basis` saying
how each was arrived at. A second detection call dates the blocks that resolved
without one.

And `catchments.py` was setting no jurisdiction on any search area, so every
detection inherited a blank and the EUDR country fell back to the config
default - which declared Washington and Californian harvest as Canadian.

## 0.22.x — output structure, and a census before submission

Each run writes to its own folder under the outbox, named for the month and the
run, with the stages in numbered subfolders. Every run is kept.

Quarantine moved out of the library to its own configurable path, keyed by run
because a month can fail more than once. Files there are named for their state,
so one moved out of context still says what it is, and a plain-language note
records what stopped it. The library holds finished months only.

A census prints before anything is submitted: everything the run holds, grouped
by whether it is finished, will be searched, or did not resolve, each with a
line saying what that category means. It is the last point at which the shape of
a month can be reviewed before the numbers change.

The desktop detection window is a month-to-month range rather than a single
month. A backwards range is refused rather than silently swapped.

## 0.21.x — producer-declared harvest areas

**P1d**, and a fourth traceability value, **declared**. A supplier exports their
own harvest areas and they are taken at their word.

Checking them against a register was tried and abandoned: of 63 distinct timber
marks in one batch, 21 appeared in the BC tenure register, because the largest
suppliers work private fee-simple land outside Crown tenure by definition. Where
a mark does resolve the geometry matches almost exactly — 38.01 ha against
38.01 ha, centroids 1.3 m apart — so the register is kept only for finding a
producer name better than a placeholder.

Read with the rest of the drop and passed through the split like everything
else. Deduplicated: 1,450 features became 370 distinct, because a block feeding
several booms is exported once per boom. Longitude given in 0–360 convention is
normalised. Points without boundaries, slivers and reversed dates are annotated
rather than dropped.

A feature belongs to every month it had production in — from the production
dates, which are complete, rather than the harvest dates, which are half
populated and include one placeholder reading 2001-12-31.

## 0.20.x — the EUDR projection

The four regulated fields — `ProducerName`, `ProducerCountry`,
`ProductionPlace`, `Area` — added to a month before validation, and stripped to
just those four at delivery by `harp deliver`.

Added rather than substituted, because the validator ignores extra fields and a
production lot is resolved against `harp_supplier`. Building it the other way
round would have put a four-field collection into the library and broken lot
resolution; that was caught before it shipped.

A field with no value is omitted rather than emitted empty. A missing field is
Recommended; a blank one is Required.

`Area` is measured from the geometry being shipped, never inherited from a
parent. `ProducerCountry` maps `BC` to `CA` and everything else to `US` —
including our `CA`, which is California.

## 0.19.x — the producer name comes from the register

`ProducerName` carried from the tenure register at the point of resolution, with
the client's alias kept beside it.

Two provenance files had gone to a customer naming the producer as `WWW`, a code
in the client's system that turned out to cover six unrelated holders. The
register name was already being fetched and discarded.

A bare supplier code is never used as a producer name. Where nothing named a
holder, the field is left empty.

## 0.18.x — the whole month in one command

Detection folded into a run. `harp run --month YYYY-MM` goes from the client's
drop to a staged library month.

It used to stop after the split and leave detection to a second command. That
invited runs that looked finished and were not — and because the run log only
covered the first four stages, a run that never reached detection looked
identical on disk to one that had. Everything now writes to the same log, and
the summary says where the run stopped.

`detect`, `enrich` and `union` remain, as ways to resume when a run got partway
and the service did not answer.

## 0.17.x — stated areas, and a jurisdiction fix

`harp areas` records an operating area for a supplier nothing else can place.
Every entry carries who stated it, when, and what it rests on. Only a supplier's
own words count as declared.

`harp mills` no longer places a non-BC supplier in a BC district.

## 0.16.x — the library, and lots

A month is validated, cleaned and revalidated, then staged for approval. Nothing
is declared from an unapproved month.

`harp lot` walks a production lot back through the delivery record: pulp weight
and species split become bone-dry tonnes of chips, doubled, and the walk goes
back until each species target is met.

## 0.15.x — the detection round trip

Wired to the NGIS detection service. What comes back carries a date, an area and
a feature type, and no supplier — so attribution is recovered by spatial join
against the per-supplier geometry the union was built from.

## 0.14.x — a search area is never declared

Titled parcels joined the search areas. Across one month they ran to 303,434 ha
against 71,274 ha of detected harvest. A parcel is the ownership boundary; the
cut is somewhere inside it.

## 0.13.x — tiers and traceability

`plot_claimable` replaced by `harp_traceability`. The flag asserted a regulatory
position, and whether a tier satisfies a given test is a judgement for whoever
makes the declaration.

## 0.12.x and earlier

Catchments, the supplier alias table, the US routes, and the BC resolver ladder.
See `docs/HPA1_Decisions_Log_v1_7.md` for the reasoning behind each, with dates
and reversals.

---

## Installing

    pip install -e .                 # harp itself
    pip install -e ../bcparcel       # private marks to titled parcels
    pip install -e ../eudr_geojson   # validating a month
    pip install -e ../eudr_clean     # cleaning what fails

Editable, because all four are moving. The EUDR libraries are imported where
they are used, so a run that stops before staging needs neither.

`shapely` and `pyproj` are needed for geodesic area and geometric deduplication.
Without them a run says what it could not do rather than doing it wrongly.

## Not built

- **A prefetch for the tenure register.** Every source runs three separate
  queries before anything else, and nothing is cached between runs, so a rerun
  of the same month costs as much as the first. Batching the identifiers into
  one query per field would take roughly 660 requests down to 15. The single
  biggest improvement available, and contained.
- **An append-only registry store.** The private mark registry rebuilds from the
  extracts folder each run.
- **`sce_base` output.** TraceMark wants rows rather than GeoJSON. The schema is
  recorded in Appendix B of the design document.

## Known open

- **`apply_completion_rule`** is in both configs and read nowhere. It looks like
  it governs resolution and does not.
- **How current the detection table is.** A Georgia control returned nothing
  after 2 June while the Pacific Northwest ran to mid-August, which looks like a
  stale regional copy rather than a lag.
- **A sub-four-hectare detection comes back as a point.** It carries an area but
  no boundary, and whether a point is admissible as a plot is undecided.
- **Whether a lot's weight is air-dry**, and the direction of the client's
  `BDU/m3` factor. Both assumed and both defensible; neither confirmed. The
  chips-to-pulp ratio the run reports is the check on it.
- **Declaration window** assumed 24 months, unconfirmed with the client.
- **`COS` and `WEW`** remain unexplained supplier codes. `WWW` is resolved — a
  log broker rather than a harvester.

## Blocked on the client

- **June deliveries.** The lot list is June and the delivery record is July, so
  the walkback has never run against a matching month.
- **Six months of back data.** A lot reaches past the month it was made.
- **April 2026 scaled timbermarks**, never received. The extracts are per month,
  not cumulative, so a missing month is a gap.
