# Ohio Biosolids Land Application Pipeline

**[Explore the data →](https://kkanjin.github.io/ohio-biosolids-pipeline/)**

A scheduled data pipeline that tracks where treated sewage sludge is spread on
Ohio farmland, and whose drinking water it lands near.

Ohio EPA publishes every permitted biosolids application field in the state, but
only through a map viewer — one field at a time, no download, no totals. This
pulls the whole dataset weekly, joins it to watershed boundaries, drinking water
protection areas and sole source aquifers, stores dated snapshots, and
regenerates the public explorer from the warehouse. It runs itself.

---

## Why this exists

Biosolids permits are issued one facility at a time. No document anywhere shows
the cumulative picture, because no one holds all the permits at once. That gap
makes some reasonable questions unanswerable:

- Which subwatersheds receive biosolids from the most separate facilities?
- How much permitted acreage sits inside drinking water protection areas?
- When several cities apply into one watershed, who sees the total?
- Which fields are new since last quarter?

Answering those needs the whole dataset in one place. This pipeline puts it there.

---

## What it found

**44,485 acres of permitted biosolids land sit inside the drinking water
protection areas of Ohio's community water systems** — the systems that supply
homes. A further 12,900 acres fall inside protection zones for workplace and
institutional wells.

**Eighteen separate treatment facilities are permitted to apply biosolids into a
single subwatershed** — Coon Creek–East Branch Black River, 131 fields, 3,151
acres. Two neighbouring subwatersheds on the same river carry 17 and 14
facilities. No permit document shows this, because each was approved on its own.

**Bowling Green's drinking water protection area holds more biosolids acreage
than any other in Ohio — and half of it belongs to Toledo.**

| Facility | Acres inside Bowling Green's protection area |
|---|---|
| Toledo Bay View Park WWTP | 1,472 |
| Bowling Green WWTP | 842 |
| Lucas Co WRRF | 507 |
| Perrysburg WWTP | 77 |
| Napoleon WWTP | 37 |
| Village of Tontogany WWTP | 19 |

Six plants apply inside that zone. Five answer to someone other than Bowling
Green, and the largest is a city 25 miles away. Bowling Green has no role in
approving those permits and, before this analysis, no straightforward way to
know the total.

**Toledo Bay View Park WWTP reaches further than any other facility in Ohio** —
28,727 acres across 18 counties, 82% of it outside Lucas County. Measured from
the plant, the furthest field is 138.5 miles away and the acreage-weighted mean
distance is 35.5 miles. About one acre in seven lies beyond the subcontinental
divide, draining to the Ohio River rather than Lake Erie.

**Statewide, the Ohio River basin carries far more biosolids land than Lake
Erie** — 444,866 acres against 184,434. The Western Lake Erie Basin, the
watershed Ohio's 40% phosphorus reduction target is written about, holds 154,889
acres.

---

## The explorer

The live page shows every permitted field against the zones that matter, with
layers you can switch on and off:

- **Biosolids fields**, sized by acreage, coloured by whether they overlap a
  protection area — and their true boundaries as a separate layer, since a
  field's centre point can sit outside a zone its edge overlaps
- **Drinking water protection areas**, split into inner management zones
  (the innermost ring around a well), Tier 1 proximity zones, and Tier 2
  broader zones
- **Subwatershed loading**, shaded by permitted acreage
- **Sole source aquifers** and the **Lake Erie / Ohio River drainage divide**

Click a protection area and it lists every treatment plant applying inside it.
Click a subwatershed and it shows how many facilities feed it. Pick a facility
and the map traces where its material goes.

The page is regenerated from the warehouse on every run and published straight
from the workflow, so it is never committed to the repository.

---

## How it works

**Extract.** Ask Ohio EPA how many records exist, then page through the service
until it reports it has sent everything. The position marker advances by records
*received* rather than requested, so a short page never causes records to be
skipped, and the download is checked against the expected count before anything
downstream runs. The raw response is written to a dated GeoJSON file and never
edited.

**Assign.** Each active field is matched to the USGS HUC-12 subwatershed
containing its centroid, then acreage is aggregated per subwatershed along with
the number of distinct contributing facilities. Basin is read from the HUC code
itself: `04` is the Great Lakes region, `05` the Ohio River, `0410` the Western
Lake Erie subregion specifically.

**Intersect.** Fields are tested against Ohio EPA's source water protection
areas and against sole source aquifers. Zones are tiered by Ohio EPA's own area
types rather than by any threshold invented here — inner management zones,
groundwater protection areas (median 7 acres), emergency management zones (10),
Lake Erie critical assessment zones (290) and corridor management zones (2,017)
are Tier 1; broader zones are Tier 2. The Ohio River Source Water Area Watershed
is excluded entirely: its median area is 15.3 million acres, so membership tells
you nothing.

**Load.** Results go to Postgres/PostGIS.

| Table | Contents | Mode |
|---|---|---|
| `fields_current` | every active field, with geometry | replaced each run |
| `watershed_loading` | acreage and facility count per subwatershed | replaced each run |
| `subwatersheds` | polygons for those receiving biosolids | replaced each run |
| `fields_in_swpa` | field-to-protection-area overlaps | replaced each run |
| `protection_areas` | the zones those fields fall in | replaced each run |
| `ohio_counties`, `drainage_divide`, `sole_source_aquifers` | reference boundaries | written once |
| `fields_history` | dated snapshots | append-only |

`fields_history` is the reason this runs on a schedule. Ohio EPA publishes only
the current state, and the dataset's own `createdate` field records a single
2026 database migration rather than any real history — so these snapshots are
the only record of change that will exist.

Because that table can never be dropped, the pipeline migrates its schema
instead: any column added later is applied with `ALTER TABLE`, and existing rows
get NULL rather than a backfilled guess at something that was never measured.

**Publish.** The explorer is rebuilt by querying the warehouse — centroids from
PostGIS, systems aggregated in SQL, geometry read back out — and injected into a
template. Nothing goes from a dataframe straight to the page, so the database is
load-bearing rather than a write-only copy.

---

## Method notes

Five things to know before quoting any figure from this.

**These are permitted acres, not acres receiving material.** A field can be
permitted and sit unused for years. Every number here describes what is allowed,
not what happened.

**Fields are assigned to subwatersheds by centroid**, so a field straddling a
boundary goes entirely to one side. Fields average about 50 acres against
subwatersheds of 10,000–40,000, so the error is small — but it is there.

**Protection-area overlap uses whole field polygons, not centroids**, because a
7-acre wellhead zone can overlap a 50-acre field without containing its centre.
Reported acreage is each field's full area, not the overlapping portion, so
those figures are an upper bound.

**105 records carry no facility name** and are excluded from facility-level
totals. Five fields fall outside every subwatershed boundary.

**Protection areas overlap each other.** Along the Ohio River, several utilities
draw from the same water and each has its own zone, so one field can sit inside
half a dozen. Headline figures count each field once; per-system figures count
it once per system, which is correct — it really does affect each of them.

---

## Running it

```bash
git clone https://github.com/kkanjin/ohio-biosolids-pipeline.git
cd ohio-biosolids-pipeline

python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS / Linux

pip install -r requirements.txt
```

Create a `.env` file with a Postgres connection string:

```
DATABASE_URL=postgresql+psycopg://user:password@host/dbname?sslmode=require
```

Then:

```bash
python src/pipeline.py
```

About five minutes, most of it waiting on the USGS watershed service. Reference
boundaries are fetched only on the first run and read from the warehouse after
that.

For notebook work, `pip install -r requirements-dev.txt` adds Jupyter, folium
and matplotlib. The pipeline itself needs none of them.

---

## Scheduling

`.github/workflows/weekly.yml` runs the pipeline every Monday through GitHub
Actions, with the connection string held as a repository secret rather than in
the code. It can also be triggered by hand from the Actions tab.

The workflow has two jobs: the first runs the pipeline and uploads the generated
page as a build artifact, the second deploys it to GitHub Pages. The page is
never committed, so the repository stays small no matter how long this runs.

---

## Project structure

```
src/pipeline.py          the pipeline — extract, assign, intersect, load, publish
site/template.html       the explorer, with placeholders for the data
docs/                    the generated page (not tracked)
01_explore.ipynb         exploratory analysis
outputs/                 maps and derived tables
data/raw/                dated snapshots (not tracked)
.github/workflows/       the weekly schedule
```

Raw data and generated output stay out of version control. Git holds the code;
the snapshots live in the warehouse, and everything else is reproducible by
running the pipeline.

---

## Data sources

- **Ohio EPA, Division of Surface Water** — biosolids land application sites
  `geo.epa.ohio.gov/arcgis/rest/services/SurfaceWater/Biosolids/MapServer/0`
- **Ohio EPA, Division of Drinking and Ground Waters** — source water protection areas
  `geo.epa.ohio.gov/arcgis/rest/services/DrinkingWater/SWAP/MapServer`
- **Ohio EPA / ODNR** — Lake Erie drainage divide
  `geo.epa.ohio.gov/arcgis/rest/services/hydro/Hydrography/MapServer/0`
- **Ohio EPA / ODNR** — sole source aquifers
  `geo.epa.ohio.gov/arcgis/rest/services/hydro/Aquifers/MapServer/10`
- **USGS** — Watershed Boundary Dataset, HUC-12 subwatersheds
  `hydro.nationalmap.gov/arcgis/rest/services/wbd/MapServer/6`
- **US Census Bureau** — TIGER/Line county boundaries

Record counts in this README are from the pull of 13 December 2026: 16,724
records, of which 16,121 are active and 603 retired.
