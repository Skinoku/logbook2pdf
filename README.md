# logbook2pdf

Turn the CSV export of your airline's electronic logbook into a **tiny PDF laid out like an EASA paper logbook** (FCL.050 columns), with page totals, so you can copy each line straight into your paper book.

- Supported exports, auto-detected from the header: **flylog**, **smartlogbook**, **pilotnotebook**
- Single file, **Python 3.8+ standard library only**
- A 2-page month comes out at about **3 KB**

## Usage

```bash
python3 logbook2pdf.py export.csv -o logbook.pdf --rows 14
```

Set `--rows` to the number of lines on one page of *your* paper logbook.

| Option | Meaning |
|---|---|
| `--rows N` | lines per paper page (default 14) |
| `--paper a4\|letter` | page size |
| `--name "Surname Name"` | your name in the export; otherwise auto-detected (the only name present on every row). Your name in the PIC column is printed as `SELF` |
| `--assume-mp` / `--assume-ifr` | log block time as multi-pilot / IFR when the export lacks that column |
| `--include-incomplete` | keep flights without takeoff/landing data (by default they are skipped as not flown yet) |
| `--picus-as-copilot [FROM_DATE]` | log sectors marked PICUS (pilotnotebook) as CO-PILOT time instead of PIC, without the "PICUS" remark; takeoffs and landings are unchanged. With a date (`2026-12-17`), only from that day on |
| `--no-flight-number` | leave the flight number out of remarks |
| `--date-format` | default `%d/%m/%y` |
| `--page-no N` | number of the paper page you start on, printed on top |
| `--prev "total=1234:56,mp=1200:00,ld_d=150,..."` | totals from previous pages (keys: `se me mp total ld_d ld_n night ifr pic cop dual instr sim`) |
| `--start-line N` | paper line (1 = first) where the first flight goes; lines above are left blank |
| `--from FLIGHT` / `--to FLIGHT` | first / last flight to print: `2026-12-07`, `2026-12-07 16:25` (off-block), `EN278`, `2026-12-07 EN278` (dates also as `07/12/2026`) |
| `--page-prev "..."` | totals of the lines already written on the current page (normally computed automatically, see below) |
| `--state state.json` | remember where you stopped (totals, page, row, last flight) and continue there next time |

### Monthly workflow

```bash
# first time: where your paper logbook currently stands
python3 logbook2pdf.py nov.csv --state state.json --page-no 37 \
        --prev "total=2345:10,mp=2345:10,ifr=2345:10,cop=2100:00,pic=245:10,ld_d=210,ld_n=95"
# next months: just pass the new export (overlapping periods are fine,
# flights already printed are skipped)
python3 logbook2pdf.py dec.csv --state state.json
```

### Starting halfway down a page

```bash
python3 logbook2pdf.py dec.csv --page-no 40 --start-line 6 --from "2026-12-08 EN397" \
        --prev "total=2345:10,..."
```

Lines 1-5 stay blank. If the export also contains the 5 flights before `--from`, they are assumed to be the ones already on lines 1-5 and their times go into *TOTAL THIS PAGE* automatically. If not, you get a warning and can pass those totals with `--page-prev`. `--prev` is always the *TOTAL TIME* at the bottom of the previous paper page. Line numbers are printed in the left margin.

### Merging exports

You can pass several files, even in different formats. Duplicate flights (same date and off-block time) are merged: the first file listed wins, and its empty cells are filled from the others. For example, `flylog.csv smartlogbook.csv` gets multi-pilot/IFR from flylog and night time from smartlogbook.

## What each export provides

| | flylog | smartlogbook | pilotnotebook |
|---|---|---|---|
| Airport codes | IATA | ICAO | ICAO |
| Night time | – | ✓ | ✓ |
| IFR time | ✓ | – | ✓ |
| Multi-pilot time | ✓ | – | – |
| PIC / co-pilot time | ✓ | from crew names | ✓ (+ PICUS) |

Missing data is left blank and reported as a warning, never invented.

## Why the PDF is so small

- standard-14 fonts (Helvetica), nothing embedded
- grid and headers drawn **once** as a shared Form XObject, reused by every page
- text placed with short relative moves; zero values are left blank
- all dictionaries packed into one compressed object stream, compressed cross-reference stream, no metadata
- if the optional [`zopfli`](https://pypi.org/project/zopfli/) package is installed (`pip install zopfli`), it is used instead of zlib (about 3–5% smaller)

## Disclaimer

This is a helper to copy data, not an official record. Check every entry against your company's records before writing it into your logbook.
