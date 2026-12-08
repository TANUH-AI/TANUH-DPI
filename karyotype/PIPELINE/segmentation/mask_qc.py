"""Refinement + quality control of box-prompted instance masks (numpy + opencv only).

Shared by the SAM2 pseudo-label generator (TRAINING/scripts/sam2_pseudomasks.py, cluster) and the website pipeline.
A "mask" here is a per-chromosome binary instance mask produced by a segmentation model from a box prompt; the
prompt box is only the prompt, never the mask, and the box-level Otsu threshold is only a QC signal.

Per instance, in this order:
  1. clip the raw mask to its prompt box + `margin_px` (the "window", integer pixel coords, clipped to the image);
  2. count connected components (8-connectivity) and keep the largest one;
  3. fill holes;
  4. QC on this refined mask: area, fill_ratio (area / prompt-box area), mask-bbox IoU with the prompt box,
     dark_fraction (fraction of mask pixels <= the Otsu threshold of the prompt-box crop: chromosomes are dark on a
     light background), max overlap with any neighbour's refined mask before resolution, measured as intersection
     over the SMALLER of the two masks (symmetric: a mask that swallowed a neighbour is flagged as well as the
     neighbour; intersection / own area is also recorded as max_overlap_own);
  5. resolve overlaps between instances deterministically: a pixel claimed by several refined masks goes to the
     instance in which it lies deepest (largest L2 distance to that mask's boundary); ties -> higher sam_score ->
     lower instance index. Resolution never adds pixels; the resolved mask is what gets encoded;
  6. reject rules (configurable, saved with the outputs) -> status accepted|rejected + reject_reasons, and a combined
     confidence in [0, 1] = geometric mean of sam_score, bbox_iou, largest_cc_fraction, dark_fraction and
     (1 - max_overlap).

Coordinates: prompt boxes are continuous [x1, y1, x2, y2] as given (VOC values, also what the box prompt receives);
pixel (row r, col c) covers [c, c+1) x [r, r+1), so the bbox of a mask is [min_c, min_r, max_c + 1, max_r + 1].
"""
import copy
import math

import cv2
import numpy as np

try:  # package import (website pipeline) or flat import (cluster: rle.py copied next to this file)
    from . import rle as _rle
except ImportError:  # pragma: no cover
    import rle as _rle

DEFAULT_QC_CONFIG = {
    "version": "mask_qc_v1",
    "margin_px": 4,                   # window = prompt box expanded by this many pixels (clipped to the image)
    "connectivity": 8,
    "min_area": 30,                   # px, refined mask (before overlap resolution)
    "min_final_area": 30,             # px, resolved mask (what is encoded)
    "min_fill_ratio": 0.15,           # area / prompt-box area
    "max_fill_ratio": 0.95,
    "min_bbox_iou": 0.5,              # IoU(mask bbox, prompt box)
    "min_largest_cc_fraction": 0.8,   # largest component / all pixels of the clipped raw mask
    "min_dark_fraction": 0.5,         # mask pixels <= Otsu threshold of the prompt-box crop
    "max_overlap": 0.3,               # max over neighbours of |own & other| / min(|own|, |other|), pre-resolution
    "min_sam_score": 0.5,             # model's own predicted mask quality
    "reject_duplicate_boxes": True,   # identical prompt boxes cannot be split into separate instances by a prompt
    "overlap_resolution": "max_inner_distance_then_sam_score_then_index",
    "confidence": "geometric_mean(sam_score, bbox_iou, largest_cc_fraction, dark_fraction, 1 - max_overlap)",
}

REASONS = ("empty", "duplicate_box", "area_lt_min", "fill_ratio_low", "fill_ratio_high", "bbox_iou_low",
           "largest_cc_low", "dark_fraction_low", "overlap_high", "sam_score_low", "final_area_lt_min")


def qc_config(overrides=None):
    cfg = copy.deepcopy(DEFAULT_QC_CONFIG)
    for k, v in (overrides or {}).items():
        if k not in cfg:
            raise KeyError(f"unknown QC config key {k!r}")
        cfg[k] = v
    return cfg


# ------------------------------------------------------------------ geometry
def window(box, shape, margin):
    """Integer window [x1, y1, x2, y2) = prompt box + margin, clipped to the image of `shape` (H, W)."""
    h, w = shape[:2]
    x1, y1, x2, y2 = [float(v) for v in box]
    wx1, wy1 = max(0, int(math.floor(x1)) - margin), max(0, int(math.floor(y1)) - margin)
    wx2, wy2 = min(w, int(math.ceil(x2)) + margin), min(h, int(math.ceil(y2)) + margin)
    return [wx1, wy1, max(wx1, wx2), max(wy1, wy2)]


def box_area(b):
    return max(0.0, float(b[2]) - float(b[0])) * max(0.0, float(b[3]) - float(b[1]))


def box_iou(a, b):
    iw = min(float(a[2]), float(b[2])) - max(float(a[0]), float(b[0]))
    ih = min(float(a[3]), float(b[3])) - max(float(a[1]), float(b[1]))
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    union = box_area(a) + box_area(b) - inter
    return float(inter / union) if union > 0 else 0.0


def mask_bbox(mask, offset=(0, 0)):
    """[x1, y1, x2, y2] (exclusive end) of a boolean mask, shifted by offset (ox, oy); None if empty."""
    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return None
    ox, oy = offset
    return [int(xs.min()) + ox, int(ys.min()) + oy, int(xs.max()) + 1 + ox, int(ys.max()) + 1 + oy]


# ------------------------------------------------------------------ morphology
def largest_component(mask, connectivity=8):
    """-> (largest connected component, number of components, largest / total pixel fraction)."""
    m = np.asarray(mask, bool)
    total = int(m.sum())
    if total == 0:
        return np.zeros_like(m), 0, 0.0
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=connectivity)
    if n <= 2:  # background + one component
        return m.copy(), n - 1, 1.0
    areas = stats[1:, cv2.CC_STAT_AREA]
    k = int(np.argmax(areas)) + 1          # argmax -> lowest label on ties: deterministic
    return lab == k, n - 1, float(areas[k - 1] / total)


def fill_holes(mask):
    """Fill background regions not connected (4-connectivity) to the border of the array."""
    m = np.asarray(mask, bool)
    if not m.any():
        return m.copy()
    pad = np.pad(m, 1).astype(np.uint8)
    ff = pad.copy()
    cv2.floodFill(ff, np.zeros((pad.shape[0] + 2, pad.shape[1] + 2), np.uint8), (0, 0), 1, flags=4)
    holes = ff[1:-1, 1:-1] == 0
    return m | holes


def otsu_threshold(gray_crop):
    """Otsu threshold of a uint8 crop (pixels <= threshold are the dark class); None for an empty crop."""
    g = np.asarray(gray_crop)
    if g.size == 0:
        return None
    if g.dtype != np.uint8:
        g = np.clip(g, 0, 255).astype(np.uint8)
    t, _ = cv2.threshold(g.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(t)


def dark_fraction(gray_win, mask_win, threshold):
    n = int(mask_win.sum())
    if n == 0 or threshold is None:
        return 0.0
    return float((gray_win[mask_win] <= threshold).sum() / n)


# ------------------------------------------------------------------ QC rules
def reject_reasons(qc, cfg):
    r = []
    if qc["area_refined"] == 0:
        return ["empty"] + (["duplicate_box"] if qc.get("duplicate_of") is not None else [])
    if qc.get("duplicate_of") is not None and cfg.get("reject_duplicate_boxes", True):
        r.append("duplicate_box")
    if qc["area_refined"] < cfg["min_area"]:
        r.append("area_lt_min")
    if qc["fill_ratio"] < cfg["min_fill_ratio"]:
        r.append("fill_ratio_low")
    if qc["fill_ratio"] > cfg["max_fill_ratio"]:
        r.append("fill_ratio_high")
    if qc["bbox_iou"] < cfg["min_bbox_iou"]:
        r.append("bbox_iou_low")
    if qc["largest_cc_fraction"] < cfg["min_largest_cc_fraction"]:
        r.append("largest_cc_low")
    if qc["dark_fraction"] < cfg["min_dark_fraction"]:
        r.append("dark_fraction_low")
    if qc["max_overlap"] > cfg["max_overlap"]:
        r.append("overlap_high")
    if qc["sam_score"] < cfg["min_sam_score"]:
        r.append("sam_score_low")
    if qc["area_final"] < cfg["min_final_area"]:
        r.append("final_area_lt_min")
    return r


def combined_confidence(qc):
    if qc["area_refined"] == 0:
        return 0.0
    parts = [qc["sam_score"], qc["bbox_iou"], qc["largest_cc_fraction"], qc["dark_fraction"], 1.0 - qc["max_overlap"]]
    parts = [min(1.0, max(0.0, float(p))) for p in parts]
    if min(parts) <= 0:
        return 0.0
    return float(math.exp(sum(math.log(p) for p in parts) / len(parts)))


# ------------------------------------------------------------------ one image
def refine_image(masks, boxes, scores, gray, cfg=None):
    """Refine + QC + resolve all instances of one image.

    masks : sequence of N full-image boolean arrays (H, W) (e.g. an (N, H, W) numpy array), raw model output,
            in the same order as `boxes`
    boxes : N prompt boxes [x1, y1, x2, y2] (image pixel coords)
    scores: N model mask-quality scores (SAM predicted IoU)
    gray  : (H, W) uint8 image used for the Otsu dark-fraction check
    Returns a list of N dicts: window, mask (resolved boolean mask of the window), qc, confidence, status,
    reject_reasons. Deterministic for identical inputs.
    """
    cfg = cfg or DEFAULT_QC_CONFIG
    H, W = gray.shape[:2]
    n = len(boxes)
    if len(masks) != n or len(scores) != n:
        raise ValueError(f"{len(masks)} masks / {len(scores)} scores for {n} boxes")
    conn = int(cfg.get("connectivity", 8))
    seen, out = {}, []
    for i in range(n):
        box = [float(v) for v in boxes[i]]
        wx1, wy1, wx2, wy2 = win = window(box, (H, W), int(cfg["margin_px"]))
        raw = np.asarray(masks[i], bool)
        if raw.shape != (H, W):
            raise ValueError(f"mask {i} has shape {raw.shape}, image is {(H, W)}")
        clipped = raw[wy1:wy2, wx1:wx2]
        lcc, ncomp, lfrac = largest_component(clipped, conn)
        refined = fill_holes(lcc)
        area = int(refined.sum())
        bx1, by1, bx2, by2 = [int(round(v)) for v in box]
        bx1, by1, bx2, by2 = max(0, bx1), max(0, by1), min(W, bx2), min(H, by2)
        thr = otsu_threshold(gray[by1:by2, bx1:bx2]) if (bx2 > bx1 and by2 > by1) else None
        mb = mask_bbox(refined, (wx1, wy1))
        key = tuple(round(v, 3) for v in box)
        qc = {
            "sam_score": float(scores[i]),
            "area_raw_in_window": int(clipped.sum()),
            "area_raw_outside_window": int(raw.sum()) - int(clipped.sum()),
            "n_components": int(ncomp),
            "largest_cc_fraction": round(lfrac, 5),
            "area_refined": area,
            "fill_ratio": round(area / box_area(box), 5) if box_area(box) > 0 else 0.0,
            "mask_bbox": mb,
            "bbox_iou": round(box_iou(mb, box), 5) if mb else 0.0,
            "otsu_threshold": thr,
            "dark_fraction": round(dark_fraction(gray[wy1:wy2, wx1:wx2], refined, thr), 5),
            "max_overlap": 0.0,
            "max_overlap_with": None,
            "max_overlap_own": 0.0,
            "duplicate_of": seen.get(key),
        }
        if key in seen:                     # both members of a duplicate pair are flagged
            first = out[seen[key]]["qc"]
            if first["duplicate_of"] is None:
                first["duplicate_of"] = i
        else:
            seen[key] = i
        out.append({"index": i, "box": box, "window": win, "refined": refined, "qc": qc})

    # overlaps between refined masks (before resolution)
    for i in range(n):
        a = out[i]
        if a["qc"]["area_refined"] == 0:
            continue
        ax1, ay1, ax2, ay2 = a["window"]
        for j in range(n):
            if j == i or out[j]["qc"]["area_refined"] == 0:
                continue
            bx1, by1, bx2, by2 = out[j]["window"]
            ix1, iy1, ix2, iy2 = max(ax1, bx1), max(ay1, by1), min(ax2, bx2), min(ay2, by2)
            if ix1 >= ix2 or iy1 >= iy2:
                continue
            ma = a["refined"][iy1 - ay1:iy2 - ay1, ix1 - ax1:ix2 - ax1]
            mb_ = out[j]["refined"][iy1 - by1:iy2 - by1, ix1 - bx1:ix2 - bx1]
            inter = int((ma & mb_).sum())
            if inter == 0:
                continue
            own = inter / a["qc"]["area_refined"]
            iomin = inter / min(a["qc"]["area_refined"], out[j]["qc"]["area_refined"])
            if iomin > a["qc"]["max_overlap"]:
                a["qc"]["max_overlap"], a["qc"]["max_overlap_with"] = round(iomin, 5), j
            a["qc"]["max_overlap_own"] = max(a["qc"]["max_overlap_own"], round(own, 5))

    # deterministic overlap resolution: owner = deepest inner distance, ties -> higher score -> lower index
    owner = np.full((H, W), -1, np.int32)
    best = np.zeros((H, W), np.float32)
    order = sorted(range(n), key=lambda k: (-out[k]["qc"]["sam_score"], k))
    for k in order:
        o = out[k]
        if o["qc"]["area_refined"] == 0:
            continue
        x1, y1, x2, y2 = o["window"]
        pad = np.pad(o["refined"], 1).astype(np.uint8)
        dist = cv2.distanceTransform(pad, cv2.DIST_L2, 5)[1:-1, 1:-1]
        take = o["refined"] & (dist > best[y1:y2, x1:x2])
        owner[y1:y2, x1:x2][take] = k
        best[y1:y2, x1:x2][take] = dist[take]
    for o in out:
        x1, y1, x2, y2 = o["window"]
        o["mask"] = owner[y1:y2, x1:x2] == o["index"]
        q = o["qc"]
        q["area_final"] = int(o["mask"].sum())
        q["retained_fraction"] = round(q["area_final"] / q["area_refined"], 5) if q["area_refined"] else 0.0
        o["reject_reasons"] = reject_reasons(q, cfg)
        o["status"] = "rejected" if o["reject_reasons"] else "accepted"
        o["confidence"] = round(combined_confidence(q), 5)
        del o["refined"]
    return out


def image_status(instances):
    if not instances:
        return "empty"
    acc = sum(1 for o in instances if o["status"] == "accepted")
    return "accepted" if acc == len(instances) else ("rejected" if acc == 0 else "partial")


def encode_instance(inst, shape):
    """RLE of a refine_image() instance in rle.encode_in_box form ({"box": window, "rle": ...})."""
    x1, y1, x2, y2 = inst["window"]
    full = np.zeros(shape[:2], bool)
    full[y1:y2, x1:x2] = inst["mask"]
    return _rle.encode_in_box(full, inst["window"])


# ------------------------------------------------------------------ training-image preparation
def blank_regions(image, blank_windows, protect_mask, all_windows=(), seed=0, protect_dilate_px=2, feather_px=2):
    """Paint background over `blank_windows` except where `protect_mask` (dilated) is set.

    Used to remove REJECTED chromosomes from a training image so that no unlabelled chromosome remains (the model
    would otherwise learn it as background), while accepted instances (protect_mask = union of their masks) are left
    untouched. Fill = per-channel median of the background (pixels outside `all_windows`, falling back to pixels above
    the global Otsu threshold) + seeded Gaussian noise with the background's spread; edges feathered.
    Returns (new image uint8, number of pixels blanked)."""
    img = np.asarray(image)
    h, w = img.shape[:2]
    region = np.zeros((h, w), np.uint8)
    for x1, y1, x2, y2 in blank_windows:
        region[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = 1
    protect = np.asarray(protect_mask, np.uint8)
    if protect_dilate_px > 0 and protect.any():
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * protect_dilate_px + 1, 2 * protect_dilate_px + 1))
        protect = cv2.dilate(protect, k)
    region[protect > 0] = 0
    n = int(region.sum())
    if n == 0:
        return img.copy(), 0
    bg = np.ones((h, w), bool)
    for x1, y1, x2, y2 in all_windows:
        bg[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = False
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if bg.sum() < 1000:
        t = otsu_threshold(gray)
        bg = gray > t
    px = img[bg].astype(np.float32).reshape(-1, 1 if img.ndim == 2 else img.shape[2])
    med = np.median(px, axis=0)
    std = np.minimum(px.std(axis=0), 12.0)
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal((h, w, px.shape[1])).astype(np.float32) * std
    fill = med + cv2.GaussianBlur(noise, (3, 3), 0).reshape(h, w, -1)
    alpha = region.astype(np.float32)
    if feather_px > 0:
        alpha = cv2.GaussianBlur(alpha, (2 * feather_px + 1, 2 * feather_px + 1), 0)
        alpha[protect > 0] = 0.0
        alpha = np.maximum(alpha, region.astype(np.float32) * (cv2.erode(region, np.ones((3, 3), np.uint8)) > 0))
    a = alpha[..., None]
    src = img.astype(np.float32).reshape(h, w, -1)
    out = np.clip(src * (1 - a) + fill * a, 0, 255).astype(np.uint8)
    return (out[..., 0] if img.ndim == 2 else out), n
