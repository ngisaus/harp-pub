# Harmac Pacific — TraceMark ingestion schema

| | |
|---|---|
| Version | 1.2 |
| Date | 26 October 2026 |
| Writer | `tools/tracemark_export.py` and `tools/tracemark_load.py`, HARP 0.64.0 |
| Target | `tracemark_integration.sce_base`, `.production_batch`, `.transaction` |
| Status | Reviewed by the TraceMark team (21 October); loaded into Harmac DEV. Changes since v1.0 in §9. |

Supersedes v0.6, which followed the Drax data model.

---

## 1. Scope

HARP writes three tables. Their columns are TraceMark's, taken from
`bq show` on `ngis-harmac-tms-dev-uswe1` (20 Oct 2026) and kept in
`harp/reference/tracemark/`. Nothing is added to them.

| Table | Rows, Jan–Sep 2026 | Content |
|---|---|---|
| `sce_base` | 9,334 | every supply chain entity, once |
| `production_batch` | 1,039 | 350 inbound batches, 689 outbound batches (lots) |
| `transaction` | 12 | shipments, one line per mill shipment advice |

Format: newline-delimited JSON, one row per line. Geometry is a GeoJSON
string. `tools/tracemark_load.py` writes the files to the dataset named in the
config, sending only rows not already sent, and stamps `created_at` at load
time: TraceMark's ingestion picks rows up by a recent `created_at`.

Before writing, every row is checked against the column definitions (names,
types, REQUIRED, REPEATED) and every key a row names is checked to exist.

---

## 2. Model

| HARP | TraceMark |
|---|---|
| a harvest area (piece of ground) | `sce_base` row, `sce_type` HarvestArea |
| a supplier's deliveries in a month | inbound batch: its harvest areas in `sces` |
| a production lot | outbound batch: its inbound batches in `production_batch_keys` |
| a shipment advice | `transaction` line: the lot in `production_batch_keys` |

A batch has no quantity. The 200% walkback is HARP's; its result — which
supplier-months fed each lot — is what is written. TraceMark builds a lot's
footprint as the de-duplicated union of its inbound batches' areas.

---

## 3. sce_base

### 3.1 Entities

| `sce_type` | Rows | `sce_source` | `sce_id` | Geometry |
|---|---|---|---|---|
| HarvestArea | 9,236 | `HARP` | `<place>~<hash>` | polygon, or point below 4 ha |
| Supplier | 87 | supplier ID | supplier ID | point where the register holds one |
| ChipPile | 4 | blank | `HARMAC:PILE:<pile>` | none |
| BaledStorage | 2 | blank | `HARMAC:BALE:<warehouse>` | none |
| PortDischarge | 5 | blank | `HARMAC:DEST:<consignee>` | none |

Blank `sce_source` is the schema's first-party convention. No digester.
`Supplier` puts the entity in TraceMark's Suppliers module (v1.0 wrote
`SupplySource`).

### 3.2 Harvest areas, once each

The library holds 20,198 features for these months: an area appears in every
month its window covers and under every supplier it can be delivered through.

| Rule | Result |
|---|---|
| identical geometry, any month, any supplier | one entity |
| same place and tier, area within 5%, 95% overlap | one entity |
| different geometry under the same place name | separate entities |

`sce_id` is the place name first seen and the first 8 hex digits of a hash
of the outline first seen. Rebuilding from the same library gives the same
key. The row carries the latest outline, unmodified. 135 entities changed
outline between months; listed in `export_report.json`.

### 3.3 Columns

| Column | HarvestArea | Others |
|---|---|---|
| `commodity` | `Timber` | `Timber` |
| `name` | production place | supplier name, pile, warehouse, consignee address |
| `country` | empty - filled by TraceMark's geo match | ISO 3166 alpha-2 where there is no geometry |
| `province` | empty - geo match | two-letter code (BC, WA) where there is no geometry |
| `district` | empty - geo match | empty |
| `custom_fields` | §3.4 | register fields (supply sources) |
| `linkages` | every supplier whose deliveries reach the area, in any month: `{dest_type: Supplier, dest_source, dest_id}`; then every chip pile its supplier-months fed: `{dest_type: ChipPile, dest_source: "", dest_id: HARMAC:PILE:<pile>}`. No volume | suppliers: every chip pile their loads were tipped on. Others empty |
| `upstream_linkages` | empty | empty |
| `created_by`, `created_at` | `harp`, run time | same |

`display_geom` is written for points only: a circle of the stated area.
`reference_*`, `processed_at`, `deleted_*` are not written.

Country, province and district are left empty wherever there is geometry, so
TraceMark fills them consistently from its districts dataset; HARP's own
values mixed `BC` and `BRITISH COLUMBIA` and sometimes carried a permit name
as the district. The HARP library keeps its values; only the export omits
them.

A linkage records only that a supply relationship is or was there - a network
view, not traceability, which runs through the batches.

A load's pile is its species, and the delivery record names the supplier and
the month. A harvest area links to a pile when a supplier delivering it tipped
that species in the same month - the footing of the inbound batch that lists
it. A supplier delivering two species in a month links its areas that month to
both piles. Baled storage and discharge destinations carry no linkages.

### 3.4 Harvest area custom fields

Group `HARP`. Empty values omitted.

production_place, precision_tier, traceability, geometry_kind, method,
evidence, source_system, timber_mark, source_id, producer_name, area_ha
(NUMERIC), harvest_start (DATE), harvest_end (DATE), harvest_date_basis,
species, species_dominant, species_basis, pulp_group_dominant,
estimated_values, is_envelope, data_note, eudr_sub_type, first_seen,
last_seen, months_seen.

---

## 4. production_batch

### 4.1 Inbound batches

| Column | Value |
|---|---|
| `supplier_code` | supplier ID, e.g. `MIDISL` |
| `batch_id` | `<SUPPLIER>:<YYYY-MM>`, or `<SUPPLIER>:<YYYY-MM>:P1` |
| `start_date`, `end_date` | the month |
| `commodity_codes` | `[Timber]` |
| `item_code` | `chips` |
| `from_description` | supplier name |
| `sces` | the harvest areas: `{source: HARP, type: HarvestArea, id}` |
| `production_batch_keys` | empty |

`sces` holds every harvest area whose delivery links
(`harp_delivery_suppliers`) include the supplier, in that month. Areas per
batch: median 77, maximum 608.

**The P1 batch** holds the log-arrival and producer-declared areas (P1a, P1d)
alone. A lot reaches those, and only those, in the two months before the
months its walk touched: logs arrive as logs before they are chipped. 36 of
the 350 inbound batches are P1 batches. Only batches some lot names are
written.

### 4.2 Outbound batches

| Column | Value |
|---|---|
| `supplier_code` | blank |
| `batch_id` | `<lot>:<YYYY-MM>`, the month of the lot list |
| `start_date`, `end_date` | earliest and latest production time, all runs |
| `commodity_codes` | `[Timber]` |
| `item_code` | grade, e.g. `M10C FB` |
| `from_description` | `Harmac Pacific, Nanaimo` |
| `sces` | empty |
| `production_batch_keys` | the inbound batches the walk reached |

The month is in the key because lot ids are reused: TIANH-110 is a February
lot and a different May lot. Inbound batches per lot: median 11, maximum 49.

A month the walk touched is named by its full batch; a month behind it by
its P1 batch; a month walked by one run and behind another, in full.

4 lot-list entries reached no harvest area and are not written (`Repulped`
×3, `X-REG`). 5 lots' deliveries do not cover 200%; they are written and
listed in the report.

---

## 5. transaction

Shipments only, one line per mill shipment advice.

| Column | Value |
|---|---|
| `transaction_header` | mill order, e.g. `HP075233-001` |
| `transaction_version`, `_line_count`, `_line` | `1`, `1`, `01` |
| `shipment_date` | ship date from the advice |
| `from_*` | CA; Harmac Pacific; BaledStorage, warehouse or catch-all |
| `to_*` | country from the ship-to address; PortDischarge by consignee |
| `eudr_operator` | `Nanaimo Forest Products Ltd` |
| `commodity_codes`, `hs_code` | `[Timber]`, `4703.21` |
| `item_code`, `item_description` | grade from the lot list; `pulp, <grade>` |
| `item_weight`, `item_unit_of_measure` | ADMT × 1000, `KG` |
| `production_period_codes` | the lot's production months |
| `production_batch_keys` | `[{batch_id: <lot>:<month>, supplier_code: ""}]` |
| `lot_number` | lot id |
| `production_date` | lot's last production date |
| `end_user_po` | customer PO |
| `ship_to`, `ship_to_name` | consignee code, address |
| `sold_to_name` | customer on the advice |
| `carrier_name`, `additional_reference` | vessel, voyage number |

A shipment is matched to its lot by the mill order (advice order number
against the lot list's In Dispo), otherwise to the last lot of that id
finished before it shipped. All 12 matched. `eudr_relevant` is not set.

---

## 6. Worked example: HAN-267

| Step | Table | Row |
|---|---|---|
| Shipment | `transaction` | `HP075233-001`, 20 Sep 2026, 1,228,966 kg, to `HARMAC:DEST:HAN` (KR) |
| Lot | `production_batch` | `HAN-267:2026-09`, 1–8 Sep 2026, M10C FB, 49 inbound batches |
| Inbound | `production_batch` | e.g. `CAHOY:2026-09`, `CAHOY:2026-08`, `CAHOY:2026-07:P1` |
| Areas | `sce_base` | 1,573 harvest areas across 22 suppliers |

The walk reached 102 loads from 23 suppliers back to 31 Aug, so August and
September are named in full and June and July by their P1 batches. One
supplier's deliveries resolve to no harvest area; listed in the report.

---

## 7. Against the HARP lot packages

For each of the 689 lots, the footprint assembled from the tables was
compared with the plots of the HARP lot package for the same lot.

| | Lots |
|---|---|
| footprint contains every package plot | 689 |
| identical | 292 |
| footprint has extra entities | 397 |

The extra entities are detections lying at least half inside a
producer-declared area that is also in the footprint. The package drops
these across months; the tables cannot, because an inbound batch is shared by
every lot that names it. Polygon area changes by 0.7% on the largest
difference (HAN-264, 95 entities). HAN-267: 1,509 package plots, 1,573
footprint entities.

---

## 8. Open points for the TraceMark team

| # | Point | Written as |
|---|---|---|
| 1 | Inbound batch grain | supplier-month, plus P1 subset |
| 2 | Inbound deliveries as transactions | not written |
| 3 | `supplier_code` of Harmac's own lots | blank |
| 4 | `batch_id` format | `<SUPPLIER>:<YYYY-MM>[:P1]`, `<lot>:<YYYY-MM>` |
| 5 | `sce_base` custom fields: free-form, or configured first | free-form, group `HARP` |
| 6 | `sce_type` names must match the app's list | HarvestArea, Supplier, ChipPile, BaledStorage, PortDischarge |
| 7 | Updating or retiring an entity whose outline changes | resend with the latest outline |
| 8 | Commodity code | `Timber` |
| 9 | Geometry as GeoJSON strings; invalid geometry on load | GeoJSON, unmodified |
| 10 | Supplier codes must exist in the TraceMark supplier list | 47 supplier codes in inbound batches; `HARP` as harvest-area `sce_source` |
| 11 | `item_code` values must exist in the product catalogue | `chips` (inbound); lot grades, e.g. `M10C FB` |
| 12 | `HarvestArea` registered as a primary SCE type, so assessments run on it | `HarvestArea` |
| 13 | A new `transaction_version` restarts the DDS | a rebuild resends unchanged shipments at version 1 |

---

## 9. Changes from v1.0

v1.1 from the TraceMark team, 22-26 October. v1.2 (26 October) adds the chip
pile linkages, so the Chip Piles screen shows the ground behind each pile.

| | v1.0 | v1.1 | v1.2 |
|---|---|---|---|
| Supplier entities | `SupplySource` | `Supplier` | same |
| Country, province, district | HARP's values | empty where there is geometry, for the geo match | same |
| Linkages | none | harvest area → supplier | plus harvest area → chip pile, supplier → chip pile |
| `created_at` | when exported | when loaded | same |
| Points | geometry only | plus a `display_geom` circle | same |
| Loading | `bq load` by hand | `tools/tracemark_load.py` | same |

## 10. Changes from v0.6

| Area | v0.6 | v1.0 |
|---|---|---|
| Target | Drax data model | TraceMark integration schema |
| Files | sce_base, sce_custom_*, sce_linkages, transaction_* (CSV) | sce_base, production_batch, transaction (NDJSON) |
| Harvest areas | one row per month per supplier (37,777) | one row per piece of ground (9,236) |
| Inbound batch | supplier ID | supplier-month, and P1 subset |
| Lot scope | `sce_linkages.batch_id` | outbound batch `production_batch_keys` |
| Transactions | delivery, production, recipe, shipment | shipment |
| `event_time`, replay | written | removed |
| Digester | catch-all entity | removed |
| Custom fields | `sce_custom_<level>` tables | `custom_fields` array on `sce_base` |
| Shipment weight | gross kg | ADMT × 1000 kg |
| Shipment grade | from the advice | from the lot list |
