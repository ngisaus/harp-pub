# HARP 2.0 — notes

> **Spitballing only.** Thinking out loud on 19 October 2026, prompted by the
> question of adapting HARP to other wood-fibre clients. Not a plan, not a
> commitment, not reviewed. Nothing here is scheduled.

| | |
|---|---|
| Version | 0.1 |
| Date | 19 October 2026 |
| Status | Discussion note |

---

## Question

Could HARP become a generic product for wood-fibre companies? Not only
resolving geometry, but resolving and mapping the supply chain: stages,
batches and transactions. A new client's paperwork would be slotted into
standard stages (production lots, incoming deliveries, shipments, and so on).

## Short answer

The ideas in HARP are general; the code around them is Harmac-shaped. Split it
into a general core and a client profile, rather than rewrite it, and do that
when a second real client exists to test against.

## Already general — keep

- Precision tiers, and geometry used verbatim.
- Files recognised by structure, not names.
- Regional register lookups (BC tenure, WA Forest Practices permits), keyed by
  identifier format.
- Harvest detection to narrow broad areas.
- The decisions log.

## Harmac-specific today

- Pulp groups, the species ruling, conversion factors.
- The LIFO chip pile rule and the 200% walk.
- Digesters, baled storage, and the formats of the lot list, delivery summary
  and shipment advice.

Much of this lives in code rather than configuration, which is what makes
reuse hard.

## Design sketch

1. **A batch-based supply-chain model at the centre.** The same stages for
   every client: origin, receipt, storage/mixing, conversion, dispatch. Each
   stage produces batches, and each batch names its input batches. This is
   TraceMark's model, so the export becomes a straight mapping.
2. **Readers per document type, slotted by stage.** Receipt record,
   production lot list, shipment document, and so on. Each reader converts one
   format into the standard records. A new client mostly means new readers.
3. **Origin lookups as plug-ins.** A table of identifier patterns (BC timber
   mark, WA permit number, supplier GeoJSON, ...), each mapped to a lookup and
   a precision tier. A new jurisdiction is a new entry.
4. **Mixing rules as configuration**, per storage point: LIFO, FIFO, silo,
   direct feed, mass-balance window. The current walkback becomes one rule
   among several.
5. **A client profile per company:** stages, which documents feed which stage,
   mixing rules, conversion factors, species groups. Harmac becomes the first
   profile.
6. **Exporters at the end:** TraceMark, EU Information System GeoJSON, lot
   packages, all reading the standard model.
7. **Cloud-first:** one container, one run per client per month.

## Timing

Do not build it speculatively; abstractions drawn from one client come out
wrong. When a second client arrives, move Harmac's specifics into its profile
while building the second. Refactor, do not rewrite.
