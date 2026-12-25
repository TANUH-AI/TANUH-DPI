# Forgensic: run it on your own machine

Forgensic screens claim documents (scans, photos and PDFs) for signs of forgery and gives every
document one decision:

- **PASS**: cleared automatically, no manual review needed.
- **REVIEW**: a reviewer should open it. Every flag is drawn on the page, so the reviewer sees where to look.

The command-line tool in this folder runs the same detection code and the same PASS/REVIEW rule as
the DPI website, entirely on your computer. Nothing is uploaded anywhere, and it needs no server,
database, cloud account or GPU.

## 1. Install (once)

You need **Python 3.10 or newer** and **git**.

```bash
git clone https://github.com/TANUH-AI/TANUH-DPI.git
cd TANUH-DPI
python -m venv .venv
```

Activate the environment:

| System | Command |
|---|---|
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (cmd) | `.venv\Scripts\activate.bat` |
| Linux / macOS | `source .venv/bin/activate` |

Then install the packages:

```bash
pip install -r forgensic/requirements-cli.txt
```

Install from this file rather than picking package versions yourself. It keeps OpenCV below
version 5, which breaks one of the detectors. If that ever happens anyway, affected documents go to
REVIEW with `analysis_error`; they are never wrongly cleared.

**Optional: Tesseract OCR.** With it, each finding also quotes the text next to it
(e.g. `Removed content near "Total amount" appears altered`). Without it, findings give the
location only. **Verdicts are the same either way.**

| System | How to install |
|---|---|
| Windows | Installer from https://github.com/UB-Mannheim/tesseract/wiki (default location is found automatically) |
| Ubuntu / Debian | `sudo apt install tesseract-ocr` |
| macOS | `brew install tesseract` |

If Tesseract is installed somewhere unusual, set `TESSERACT_CMD` to the full path of the
`tesseract` program.

## 2. Run

Always run from the `TANUH-DPI` folder, with the environment activated.

```bash
# one document
python -m forgensic.cli path/to/document.pdf

# a whole folder (searched recursively)
python -m forgensic.cli path/to/documents/

# a folder with one subfolder per claim, plus a claim-level decision
python -m forgensic.cli path/to/claims/ --claims -o results
```

| Option | Meaning |
|---|---|
| `-o FOLDER` | Where results go (default: `forgensic_results`) |
| `--claims` | Treat each top-level subfolder as one claim and write `claims.csv` |
| `-j N` | Documents analysed in parallel (default: half your CPU cores) |
| `--no-findings-text` | Skip quoting nearby text (faster). Verdicts are unchanged |

Supported files: PDF, JPEG, PNG, TIFF, BMP, WEBP, AVIF. File types are read from the content, so
scans saved without an extension are handled. Exact duplicate files are analysed once and marked
as duplicates.

## 3. Read the results

```
results/
  summary.csv            one row per input file (start here)
  claims.csv             one row per claim (with --claims)
  documents/0001_<name>/
    result.json          verdict, every flagged region per page, findings text
    output/debug/preview/  annotated pages with flagged regions drawn on them
```

**`summary.csv` columns**

| Column | Meaning |
|---|---|
| `file`, `claim` | input file (relative to the folder you gave) and its claim |
| `status` | `ok`, `duplicate` (same bytes as `duplicate_of`), `unsupported`, or `error` |
| `verdict` | **PASS** or **REVIEW** |
| `total_regions` | flagged regions across all pages |
| `verdict_reason` | `below_threshold` (PASS), `region_threshold` (3+ regions), `unlocalized_detection` (a page was flagged as a whole, e.g. AI-generated), `no_pages_analysed` (file could not be read), `analysis_error` / `error` (something failed during analysis; details in the `error` column) |
| `C1` … `C9` | flagged regions per forgery type (below) |
| `pages`, `seconds` | page count and processing time |
| `result_dir` | folder with that document's `result.json` and annotated pages |

**`claims.csv`**: `documents`, `pages` and `flagged` (documents sent to REVIEW), `review_pct`,
and `decision`. A claim goes to REVIEW when half or more of its documents do.

## 4. How the decision is made

Each page is checked for nine kinds of tampering:

| | Forgery type |
|---|---|
| C1 | Copy-paste within the document |
| C2 | Overwriting on existing text |
| C3 | Added content (pasted stamps, signatures, text) |
| C4 | Removed text or image (erasure, whitening) |
| C5 | Content merged from different documents |
| C6 | Watermark removal |
| C7 | Irregular spacing |
| C8 | Fully AI-generated document |
| C9 | Partially AI-generated edits |
| C10 | No editing or discrepancy found |

A document goes to **REVIEW** if any of these is true:

- **3 or more** flagged regions in total across its pages;
- a page is flagged as a whole without a region to point at (e.g. C8);
- the file, or any step of its analysis, could not be completed. A document is never cleared
  without being examined.

Otherwise it is **PASS**. The thresholds are fixed in the code (`forgensic/app/config.py`,
`forgensic/app/pipeline.py`), so every machine gives the same verdict for the same file.

## Where the code is

| File | What it does |
|---|---|
| `forgensic/cli.py` | this command-line tool |
| `forgensic/app/pipeline.py` | page rendering and the nine detectors |
| `forgensic/app/utils.py` | `build_verdict`: the PASS / REVIEW rule |
| `forgensic/app/config.py` | review threshold and preset |
| `forgensic/app/main.py`, `forgensic/tasks.py` | the web service used by the DPI website (not needed here) |
