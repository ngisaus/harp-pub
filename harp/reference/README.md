# Reference data

Five files the pipeline reads on every run, shipped with the package rather
than pointed at by hand.

They are ours, not the client's: a few hundred rows of decisions made once and
reviewed since. Requiring somebody to select them is how a run quietly loses
its mill locations and produces a month of mill-buffer search areas without
saying why.

| | |
|---|---|
| `supplier_register.csv` | who has what, and who still needs a search area |
| `supplier_aliases.csv` | supplier to forest tenure client number, with who decided and on what basis |
| `supplier_locations.csv` | mill location and natural resource district per supplier |
| `supplier_areas.csv` | operating areas stated by hand, for suppliers no register can place |
| `species_groups.csv` | scale code, genus or name to the mill's pulp group - DFIR, HEMBAL, RCEDAR |

## Keeping them current

`supplier_aliases.csv` is edited by hand, or by `harp register` when a new
supplier arrives. Every row records who accepted the match and why, because a
name match between a supplier and a tenure holder is a judgement.

`supplier_locations.csv` comes from `harp mills`, which queries BC's facility
register and matches supplier names against it. **Not regenerated on every
run** - the matching is fuzzy and costs live queries, and a stable answer is
worth more than a fresh one. Refresh it deliberately when the supplier list
changes.

Where the matcher could not place a supplier, the location was filled in by
hand from the town its source ID names, and `how_established` says so. DCT was
first placed at its head office in Vernon, 300 km inland; it is now at
Ladysmith, where its logs are received.

`species_groups.csv` is edited by hand. It maps what a tree is to the pile the
mill puts it in - scale code first, then genus, then a word in a common name,
then a default of DFIR, where the mill puts the mix. The true firs are *Abies*
and go to HEMBAL; Douglas-fir goes to DFIR. Whitewood is hemlock by genus but
goes to DFIR, because that is the pile the mill mixes it into. **It is
methodology rather than client data and should be committed** - add
`!harp/reference/species_groups.csv` to `.gitignore` after `*.csv`.

`supplier_areas.csv` is written by `harp areas`. Empty until somebody states
an area, and each entry carries who stated it and what it rests on - only a
supplier's own words count as declared.

## Overriding them

A client with different reference data sets `sources.reference.path` in
config, and these are ignored. Nothing here is edited by a run.

## One caution

`supplier_aliases.csv` and `supplier_locations.csv` carry the client's
supplier names. That is fine in an NGIS repository and would not be fine in a
public one.
