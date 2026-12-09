"""Run the Forgensic forgery-detection pipeline on your own machine.

    python -m forgensic.cli <file-or-folder> [<file-or-folder> ...] [options]

Every document gets the same PASS / REVIEW verdict the DPI website gives: this
calls the same pipeline (forgensic.app.pipeline.run_pipeline) and the same
document rule (forgensic.app.utils.build_verdict). It needs no server, Redis,
Celery, cloud storage or login -- only the packages in
forgensic/requirements-cli.txt.

What it does with the inputs
  * Folders are searched recursively. Hidden files (e.g. .DS_Store) are skipped.
  * File types are read from the file's content, not only its name, so scans
    saved without an extension (claim portals often produce names like "Z" or
    "9k=") are still analysed.
  * Byte-identical files are analysed once. Later copies are listed in
    summary.csv with `duplicate_of` and are not counted again in the totals.
  * Each document is analysed in its own folder, so two files with the same name
    in different folders can never be mixed up.

Output (default: ./forgensic_results)
  summary.csv                    one row per input file
  claims.csv                     one row per claim (only with --claims)
  documents/<NNNN>_<name>/
      result.json                verdict, regions per page, findings text
      output/debug/preview/      annotated page images (flagged regions drawn)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sys
import time
from collections import Counter, OrderedDict
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Dict, List, Optional

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".avif", ".pdf"}
CATEGORY_COLUMNS = [f"C{i}" for i in range(1, 10)]


# ── Input discovery ───────────────────────────────────────────────────────────

def sniff_extension(path: Path) -> Optional[str]:
    """Return the file's real type as an extension, from its leading bytes."""
    try:
        with open(path, "rb") as f:
            head = f.read(1024)
    except OSError:
        return None
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if b"%PDF-" in head:
        return ".pdf"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tif"
    if head.startswith(b"BM"):
        return ".bmp"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return ".avif"
    return None


def collect_inputs(inputs: List[str]) -> List[Dict[str, Any]]:
    """Expand files and folders into a stable, ordered list of input records."""
    records: List[Dict[str, Any]] = []
    for raw in inputs:
        root = Path(raw).expanduser().resolve()
        if root.is_file():
            files = [(root, root.parent)]
        elif root.is_dir():
            files = [
                (p, root)
                for p in sorted(root.rglob("*"))
                if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts)
            ]
        else:
            print(f"warning: not found, skipped: {raw}", file=sys.stderr)
            continue
        for path, base in files:
            records.append({"path": path, "base": base, "rel": path.relative_to(base).as_posix()})
    return records


def md5_of(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_name(text: str, limit: int = 60) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._")
    return (cleaned or "document")[:limit]


# ── One document (runs in its own worker process) ─────────────────────────────

def analyse_document(job: Dict[str, Any]) -> Dict[str, Any]:
    """Analyse one unique document in its own folder. Returns a summary row."""
    from forgensic.app.pipeline import build_findings_summary, run_pipeline, set_ocr_enabled
    from forgensic.app.utils import build_verdict

    src = Path(job["path"])
    doc_dir = Path(job["doc_dir"])
    input_dir = doc_dir / "input"
    input_dir.mkdir(parents=True, exist_ok=True)

    # Stage the file under its real extension inside this document's own folder.
    staged = input_dir / (safe_name(src.stem if src.suffix.lower() in SUPPORTED_EXTS else src.name) + job["ext"])
    if not staged.exists():
        shutil.copy2(src, staged)

    t0 = time.perf_counter()
    try:
        out = run_pipeline(staged, doc_dir, preset="npv_focus", enable_ocr=job["findings_text"])
        set_ocr_enabled(job["findings_text"])
        findings = build_findings_summary(out["pages"], out["results"])
        verdict = build_verdict(out["results"])
        error = ""
    except Exception as exc:  # a broken file must not stop the whole batch
        out, findings, error = {"pages": [], "results": []}, {}, f"{type(exc).__name__}: {exc}"
        verdict = {"verdict": "REVIEW", "total_regions": 0, "verdict_reason": "error",
                   "requires_manual_review": True, "unlocalized_categories": []}
    seconds = time.perf_counter() - t0

    previews = {p.page_number: p.preview_path for p in out["pages"]}
    pages = []
    per_category: Counter = Counter()
    for r in out["results"]:
        regions = [{"category_id": g.category_id, "x": g.x, "y": g.y, "w": g.w, "h": g.h}
                   for g in r.detected_regions]
        per_category.update(g["category_id"] for g in regions)
        preview = previews.get(r.page_number)
        pages.append({
            "page": r.page_number,
            "categories": list(r.predicted_categories),
            "region_count": len(regions),
            "regions": regions,
            "annotated_image": os.path.relpath(preview, doc_dir) if preview else None,
        })

    result = {
        "source_file": str(src),
        "md5": job["md5"],
        "detected_type": job["ext"],
        "verdict": verdict["verdict"],
        "requires_manual_review": verdict["requires_manual_review"],
        "total_regions": verdict["total_regions"],
        "verdict_reason": verdict["verdict_reason"],
        "unlocalized_categories": verdict.get("unlocalized_categories", []),
        "per_category": dict(sorted(per_category.items())),
        "findings_text": findings.get("summary_text", "") if isinstance(findings, dict) else "",
        "analysis_errors": verdict.get("analysis_errors", []),
        "pages": pages,
        "seconds": round(seconds, 2),
        "error": error or "; ".join(verdict.get("analysis_errors", [])),
    }
    (doc_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    return {
        "status": "error" if result["error"] else "ok",
        "pages": len(pages),
        "verdict": result["verdict"],
        "total_regions": result["total_regions"],
        "verdict_reason": result["verdict_reason"],
        "per_category": result["per_category"],
        "seconds": result["seconds"],
        "error": result["error"],
    }


# ── Batch ─────────────────────────────────────────────────────────────────────

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m forgensic.cli",
        description="Screen claim documents for forgery and give each one a PASS / REVIEW verdict.",
    )
    parser.add_argument("inputs", nargs="+", help="document files and/or folders (searched recursively)")
    parser.add_argument("-o", "--out", default="forgensic_results", help="output folder (default: %(default)s)")
    parser.add_argument("--claims", action="store_true",
                        help="treat each top-level subfolder of an input folder as one claim and write "
                             "claims.csv; a claim goes to REVIEW when half or more of its documents do")
    parser.add_argument("--no-findings-text", action="store_true",
                        help="skip OCR of the text next to each finding (faster; verdicts are unchanged)")
    parser.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                        help="documents analysed in parallel (default: %(default)s)")
    args = parser.parse_args(argv)

    out_dir = Path(args.out).expanduser().resolve()
    docs_dir = out_dir / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)

    findings_text = not args.no_findings_text
    if findings_text:
        from forgensic.app.pipeline import _resolve_tesseract_cmd
        if not _resolve_tesseract_cmd():
            print("note: Tesseract not found -- findings will give the location of each flag but not "
                  "quote the nearby text. Verdicts are unaffected.", file=sys.stderr)

    records = collect_inputs(args.inputs)
    if not records:
        print("No input files found.", file=sys.stderr)
        return 1

    # Resolve type and duplicates up front, in input order: the first copy wins.
    first_by_md5: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    jobs: List[Dict[str, Any]] = []
    for rec in records:
        suffix = rec["path"].suffix.lower()
        rec["ext"] = suffix if suffix in SUPPORTED_EXTS else sniff_extension(rec["path"])
        rec["claim"] = rec["rel"].split("/", 1)[0] if args.claims and "/" in rec["rel"] else ""
        if rec["ext"] is None:
            rec["status"] = "unsupported"
            continue
        rec["md5"] = md5_of(rec["path"])
        first = first_by_md5.get(rec["md5"])
        if first is not None:
            rec["status"] = "duplicate"
            rec["duplicate_of"] = first["rel"]
            continue
        first_by_md5[rec["md5"]] = rec
        rec["doc_dir"] = str(docs_dir / f"{len(jobs) + 1:04d}_{safe_name(rec['rel'].replace('/', '__'))}")
        jobs.append({"path": str(rec["path"]), "doc_dir": rec["doc_dir"], "ext": rec["ext"],
                     "md5": rec["md5"], "findings_text": findings_text})
        rec["job_index"] = len(jobs) - 1

    n_dup = sum(r.get("status") == "duplicate" for r in records)
    n_uns = sum(r.get("status") == "unsupported" for r in records)
    print(f"{len(records)} files: {len(jobs)} to analyse, {n_dup} duplicates, {n_uns} unsupported. "
          f"Running {min(args.jobs, len(jobs)) or 1} at a time...", flush=True)

    t0 = time.perf_counter()
    results: List[Optional[Dict[str, Any]]] = [None] * len(jobs)
    rel_by_job = {rec["job_index"]: rec["rel"] for rec in records if "job_index" in rec}
    if jobs:
        with Pool(processes=min(args.jobs, len(jobs)), maxtasksperchild=1) as pool:
            for done, (i, res) in enumerate(pool.imap_unordered(_indexed, list(enumerate(jobs))), 1):
                results[i] = res
                print(f"  [{done}/{len(jobs)}] {res['verdict']:<6} {rel_by_job[i]}", flush=True)
    wall = time.perf_counter() - t0

    # ── summary.csv ──────────────────────────────────────────────────────────
    rows = []
    for rec in records:
        row = {"file": rec["rel"], "input_root": str(rec["base"]), "claim": rec["claim"],
               "md5": rec.get("md5", ""), "detected_type": rec.get("ext") or "",
               "status": rec.get("status", ""), "duplicate_of": rec.get("duplicate_of", ""),
               "pages": "", "verdict": "", "total_regions": "", "verdict_reason": "",
               **{c: "" for c in CATEGORY_COLUMNS}, "seconds": "", "result_dir": "", "error": ""}
        if "job_index" in rec:
            res = results[rec["job_index"]]
            row.update(status=res["status"], pages=res["pages"], verdict=res["verdict"],
                       total_regions=res["total_regions"], verdict_reason=res["verdict_reason"],
                       seconds=res["seconds"], error=res["error"],
                       result_dir=os.path.relpath(rec["doc_dir"], out_dir))
            row.update({c: res["per_category"].get(c, 0) for c in CATEGORY_COLUMNS})
        elif rec.get("status") == "duplicate":
            src = first_by_md5[rec["md5"]]
            res = results[src["job_index"]]
            row.update(pages=res["pages"], verdict=res["verdict"], total_regions=res["total_regions"],
                       verdict_reason=res["verdict_reason"], result_dir=os.path.relpath(src["doc_dir"], out_dir))
        rows.append(row)
    with open(out_dir / "summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    analysed = [r for r in results if r]
    n_pass = sum(r["verdict"] == "PASS" for r in analysed)
    n_pages = sum(r["pages"] for r in analysed)
    clean_pages = 0
    for rec in records:
        if "job_index" in rec:
            data = json.loads((Path(rec["doc_dir"]) / "result.json").read_text(encoding="utf-8"))
            clean_pages += sum(p["region_count"] == 0 for p in data["pages"])

    print()
    print(f"Documents analysed : {len(analysed)}  ({n_dup} duplicate files not counted again)")
    if analysed:
        print(f"  PASS             : {n_pass}  ({100 * n_pass / len(analysed):.0f}%) -- cleared, no manual review")
        print(f"  REVIEW           : {len(analysed) - n_pass}  -- open these")
    print(f"Pages              : {n_pages}  ({clean_pages} with no finding)")
    if n_uns:
        print(f"Unsupported files  : {n_uns}  (listed in summary.csv)")
    errors = [r for r in analysed if r["status"] == "error"]
    if errors:
        print(f"Errors             : {len(errors)}  (sent to REVIEW; see the error column)")
    if analysed:
        busy = sum(r["seconds"] for r in analysed)
        print(f"Time               : {wall:.0f} s wall, {busy / max(n_pages, 1):.2f} s per page per worker")

    # ── claims.csv ───────────────────────────────────────────────────────────
    if args.claims:
        claims: "OrderedDict[str, Dict[str, int]]" = OrderedDict()
        for rec in records:
            if "job_index" not in rec or not rec["claim"]:
                continue
            res = results[rec["job_index"]]
            c = claims.setdefault(rec["claim"], {"documents": 0, "pages": 0, "flagged": 0})
            c["documents"] += 1
            c["pages"] += res["pages"]
            c["flagged"] += res["verdict"] != "PASS"
        claim_rows = []
        for claim, c in claims.items():
            pct = c["flagged"] / c["documents"]
            claim_rows.append({"claim": claim, **c, "review_pct": round(100 * pct, 1),
                               "decision": "REVIEW" if pct >= 0.5 else "PASS"})
        if claim_rows:
            with open(out_dir / "claims.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(claim_rows[0]))
                w.writeheader()
                w.writerows(claim_rows)
            n_cpass = sum(r["decision"] == "PASS" for r in claim_rows)
            print(f"Claims             : {len(claim_rows)}  ({n_cpass} PASS, {len(claim_rows) - n_cpass} REVIEW)")

    print(f"\nResults written to {out_dir}")
    return 0


def _indexed(item):
    i, job = item
    return i, analyse_document(job)


if __name__ == "__main__":
    sys.exit(main())
