# Ohio Biosolids Land Application Pipeline

Extracts every biosolids land-application record published by Ohio EPA and
stores it as a dated snapshot, so the data can be analysed and tracked over time.

## Why this exists

Ohio EPA publishes the locations where treated sewage sludge is spread on
farmland. The data is public, but it is served through a map viewer — you can
look at one field at a time, and that is all.

That makes some reasonable questions impossible to answer:

- Which treatment facilities send biosolids outside their own county, and how far?
- How much acreage does a single facility rely on, and where is it?
- Does any of this cross a watershed boundary, so that one basin's waste is
  applied to land draining into another?
- Which fields are new since last quarter?

Answering those needs the whole dataset in one place. This pipeline puts it there.

## What the data is

Each record is one permitted field where biosolids may be applied, with its
boundary geometry, the county it sits in, the supplying facility, and acreage.

As of 13 December 2026 the service holds **16,724 records**.

## How it works

The pipeline runs in four stages.

**Count.** Ask the service how many records exist. This number is kept and
checked against the download later — without it there is no way to know whether
the extract was complete.

**Fetch.** Request records one page at a time, carrying a position marker that
advances by the number of records *actually received* rather than the number
requested. A short page therefore never causes records to be skipped. Paging
stops when the service itself reports it has sent everything, rather than when
our own arithmetic says so.

**Verify.** Compare the number downloaded against the number expected. A
mismatch is reported but does not halt the run — a small difference usually
means records were added between the two requests, and discarding a good
extract over it would be the wrong trade.

**Save.** Write the records to a GeoJSON file named with the date of the pull.
Each run adds to a history instead of overwriting it. Raw files are never
edited; anything derived from them is produced separately.

## Running it

```bash
git clone https://github.com/kkanjin/ohio-biosolids-pipeline.git
cd ohio-biosolids-pipeline

python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS / Linux

pip install -r requirements.txt
python src/pipeline.py
```

Output lands in `data/raw/` as `ohio_biosolids_YYYY-MM-DD.geojson`.

## Project structure

```
src/pipeline.py      extraction pipeline
01_explore.ipynb     exploratory analysis
data/raw/            dated snapshots (not tracked in git)
outputs/             maps and figures
```

Raw data stays out of version control. Git holds the code; the snapshots are
reproducible by running the pipeline.

## Data source

Ohio EPA, Division of Surface Water — Biosolids land application sites

```
https://geo.epa.ohio.gov/arcgis/rest/services/SurfaceWater/Biosolids/MapServer/0
```

## Status

Extraction is complete and verified. In progress:

- Loading snapshots into PostGIS so changes can be tracked between runs
- Scheduled weekly execution via GitHub Actions
- Spatial analysis: facility catchment areas, cross-county transport,
  watershed boundary crossings