"""Result contract shared by every pipeline stage, the dev backend, the frontend and the report.

One metaphase image -> one CELL RESULT (JSON-serialisable dict):

{
  "schema_version": "karyo-result/1.0",
  "filename": str, "image": {"width": int, "height": int, "sha256": str},
  "stages": {<stage>: {"mode": "trained" | "pretrained" | "heuristic" | "demo" | "skipped",
                       "model": str | None, "weights_sha256": str | None, "note": str}},
         stages: detection, segmentation, classification, morphology, pairing, karyogram, abnormality
  "chromosomes": [CHROMOSOME, ...]          # every detected object, none dropped, ids 1..n stable
  "pairs": [PAIR, ...],
  "class_counts": {"1": 2, ..., "Y": 1},
  "karyogram": {"order": ["1".."22","X","Y"], "cells": [KARYO_CELL, ...]},
  "abnormality": ABNORMALITY,
  "qc": {"n_detected": int, "n_masks_ok": int, "n_centromere_estimated": int, "mean_class_conf": float|None, ...},
  "flags": [str, ...],                      # review prompts, never a diagnosis
  "limitations": [str, ...],
  "corrections": [CORRECTION, ...],         # manual edits applied (empty for a fresh result)
  "images": {"detected": dataurl, "masks": dataurl, "classified": dataurl, "karyogram": dataurl}  (dropped in JSON export)
}

CHROMOSOME = {
  "id": int, "box": [x1, y1, x2, y2], "det_conf": float | None,
  "mask": {"box": [..], "rle": {"size": [h, w], "counts": [...]}, "area_px": int,
           "source": "yolo-seg" | "sam2" | "box-threshold", "is_instance_segmentation": bool,
           "quality": {...}, "quality_score": float, "status": "ok" | "low_quality" | "rejected"},
  "classification": {"label": "1".."22"|"X"|"Y", "confidence": float | None, "top3": [[label, p], ...],
                     "probs": [24 floats] | None, "source": "model" | "heuristic" | "manual"},
  "morphology": {"length_px": float, "area_px": int, "width_mean_px": float,
                 "centreline": [[x, y], ...], "relative_length": float | None,
                 "band_profile": [floats],      # intensity along the centreline (dark = high), 64 samples
                 "centromere": {"status": "estimated" | "uncertain" | "unmeasurable",
                                "position": [x, y] | None, "t": float | None,  # fraction from p-ter
                                "p_length_px": float | None, "q_length_px": float | None,
                                "centromeric_index": float | None, "arm_ratio": float | None,
                                "morph_class": "metacentric"|"submetacentric"|"subtelocentric"|"acrocentric"|"uncertain",
                                "confidence": float, "method": str, "validated": False},
                 "orientation": {"flip": bool, "source": "centromere"|"class model"|"partner"|"none",
                                 "confidence": float, "t_display": float | None}},   # p up / q down in the karyogram
  "pair": {"pair_id": str | None, "partner_id": int | None, "role": "paired" | "extra" | "unpaired",
           "status": "confident" | "ambiguous" | "unpaired" | "extra"},
  "karyogram": {"cell": str, "slot": int},
  "flags": [str, ...],
  "provenance": {"ai_generated": bool, "human_verified": bool, "edited_fields": [str, ...]}
}

PAIR = {"pair_id": str, "class": str, "members": [id, id], "score": float, "status": "confident" | "ambiguous",
        "components": {"length": float, "centromere": float, "band": float, "class_conf": float},
        "reasons": [str, ...]}

KARYO_CELL = {"class": str, "expected": int | str, "count": int,
              "pairs": [pair_id, ...], "unpaired": [id, ...], "extra": [id, ...], "members": [id, ...]}

ABNORMALITY = {"total_count": int, "expected_total": 46, "sex_chromosomes": "XX" | "XY" | ...,
               "karyotype_candidate": str,        # ISCN-like string, always marked candidate
               "findings": [{"type": "numerical" | "sex_chromosome" | "structural_candidate" | "count",
                             "class": str | None, "observed": int | None, "expected": int | str | None,
                             "description": str, "evidence": [str, ...], "confidence": "low"|"medium"|"high",
                             "status": "candidate", "requires_expert_review": True}],
               "requires_expert_review": True, "disclaimer": str}

CORRECTION = {"op": "relabel" | "unpair" | "pair" | "delete" | "restore", "id": int, "value": ..., "at": iso time}
"""
SCHEMA_VERSION = "karyo-result/1.0"
CLASSES = [str(i) for i in range(1, 23)] + ["X", "Y"]
AUTOSOMES = CLASSES[:22]
STAGES = ("detection", "segmentation", "classification", "morphology", "pairing", "karyogram", "abnormality")
MORPH_CLASSES = ("metacentric", "submetacentric", "subtelocentric", "acrocentric", "uncertain")
DISCLAIMER = ("Research prototype. Not a validated diagnostic device. All findings are candidates generated "
              "automatically and require review by a qualified cytogeneticist.")


def _is_box(b):
    return isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b) \
        and b[2] > b[0] and b[3] > b[1]


def validate(result, check_images=False):
    """Return a list of contract violations (empty list = valid). Cheap; used by tests and the backend."""
    e = []
    if result.get("schema_version") != SCHEMA_VERSION:
        e.append(f"schema_version {result.get('schema_version')!r} != {SCHEMA_VERSION!r}")
    for k in ("filename", "image", "stages", "chromosomes", "pairs", "class_counts", "karyogram", "abnormality",
              "qc", "flags", "limitations", "corrections"):
        if k not in result:
            e.append(f"missing key {k}")
    if e:
        return e
    for s in STAGES:
        if s not in result["stages"]:
            e.append(f"stages.{s} missing")
    chroms = result["chromosomes"]
    ids = [c.get("id") for c in chroms]
    if len(set(ids)) != len(ids):
        e.append("duplicate chromosome ids")
    byid = {c["id"]: c for c in chroms}
    active = [c for c in chroms if not c.get("deleted")]
    counts = {}
    for c in chroms:
        cid = c.get("id")
        if not _is_box(c.get("box")):
            e.append(f"chromosome {cid}: bad box")
        cl = c.get("classification", {})
        if cl.get("label") not in CLASSES:
            e.append(f"chromosome {cid}: label {cl.get('label')!r} not in CLASSES")
        conf = cl.get("confidence")
        if conf is not None and not (0.0 <= conf <= 1.0):
            e.append(f"chromosome {cid}: confidence {conf} outside [0,1]")
        m = c.get("mask")
        if m is not None:
            if m.get("status") not in ("ok", "low_quality", "rejected"):
                e.append(f"chromosome {cid}: mask status {m.get('status')!r}")
            if m.get("source") == "box-threshold" and m.get("is_instance_segmentation"):
                e.append(f"chromosome {cid}: box-threshold mask must not claim instance segmentation")
        cen = c.get("morphology", {}).get("centromere", {})
        if cen.get("validated"):
            e.append(f"chromosome {cid}: centromere marked validated (no expert ground truth exists)")
        if cen.get("status") == "estimated":
            ci = cen.get("centromeric_index")
            if ci is None or not (0.0 <= ci <= 0.5):
                e.append(f"chromosome {cid}: estimated centromere with CI {ci}")
        if cen.get("morph_class") not in MORPH_CLASSES:
            e.append(f"chromosome {cid}: morph_class {cen.get('morph_class')!r}")
        p = c.get("pair", {})
        if p.get("role") not in ("paired", "extra", "unpaired"):
            e.append(f"chromosome {cid}: pair role {p.get('role')!r}")
        if not c.get("deleted"):
            counts[cl.get("label")] = counts.get(cl.get("label"), 0) + 1
    if counts != {k: v for k, v in result["class_counts"].items() if v}:
        e.append("class_counts do not match chromosome labels")
    seen = set()
    for p in result["pairs"]:
        mem = p.get("members", [])
        if len(mem) != 2 or len(set(mem)) != 2:
            e.append(f"pair {p.get('pair_id')}: needs 2 distinct members")
            continue
        for mid in mem:
            if mid not in byid:
                e.append(f"pair {p.get('pair_id')}: unknown member {mid}")
                continue
            if mid in seen:
                e.append(f"chromosome {mid} in more than one pair")
            seen.add(mid)
            if byid[mid]["classification"]["label"] != p.get("class"):
                e.append(f"pair {p.get('pair_id')}: member {mid} label differs from pair class")
            if byid[mid]["pair"].get("pair_id") != p.get("pair_id"):
                e.append(f"pair {p.get('pair_id')}: member {mid} does not point back")
        if p.get("status") not in ("confident", "ambiguous"):
            e.append(f"pair {p.get('pair_id')}: status {p.get('status')!r}")
    # karyogram must place every active chromosome exactly once
    placed = []
    for cell in result["karyogram"].get("cells", []):
        placed.extend(cell.get("members", []))
    if sorted(placed) != sorted(c["id"] for c in active):
        e.append(f"karyogram places {len(placed)} ids, expected all {len(active)} active chromosomes exactly once")
    ab = result["abnormality"]
    if not ab.get("requires_expert_review"):
        e.append("abnormality.requires_expert_review must be True")
    for f in ab.get("findings", []):
        if f.get("status") != "candidate":
            e.append(f"finding {f.get('description')!r} not marked candidate")
    if check_images:
        for k in ("detected", "masks", "classified", "karyogram"):
            if not str(result.get("images", {}).get(k, "")).startswith("data:image/"):
                e.append(f"images.{k} missing")
    return e
