"""Per-chromosome masks for the website pipeline, from the best available backend (registry order):

  yolo-seg       trained instance-segmentation model (trained on SAM2 pseudo-masks) -> true instance masks,
                 matched to the detector's boxes by box IoU
  sam2           pretrained SAM2.1 prompted with each detector box -> instance masks (pretrained, not fine-tuned)
  box-threshold  fallback: Otsu threshold inside the detector box + cleanup. NOT instance segmentation
                 (touching/overlapping neighbours inside the box are not separated); labelled as such.

Every mask gets quality indicators and a status (ok / low_quality / rejected). Overlapping instance masks are
resolved so each pixel belongs to at most one chromosome (nearest box centre, normalised by box size).
"""
import logging

import cv2
import numpy as np

from ..models import ModelSlot, registry, resolve
from ..morphology.centreline import clean_mask
from . import rle

log = logging.getLogger("pipeline.segmentation")


def _load_yoloseg(path):
    from ultralytics import YOLO
    return YOLO(str(path))


def _load_sam(path):
    from ultralytics import SAM
    return SAM(str(path))


def _slots():
    reg = registry()["segmentation"]
    return {"yolo-seg": ModelSlot("segmentation-yoloseg", "Instance segmentation (YOLO-seg)",
                                  resolve(reg["yolo-seg"]["weights"]), _load_yoloseg),
            "sam2": ModelSlot("segmentation-sam2", "Instance masks (SAM2)", resolve(reg["sam2"]["weights"]),
                              _load_sam)}


SLOTS = _slots()


def _box_iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def _mask_bbox(m):
    ys, xs = np.nonzero(m)
    if len(xs) == 0:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def _box_threshold(gray_a, comps):
    out = []
    for c in comps:
        m = np.zeros(gray_a.shape, bool)
        m[c["ys"], c["xs"]] = True
        out.append(m)
    return out, [None] * len(comps)


def _sam2(model, gray_a, comps):
    boxes = [c["box"] for c in comps]
    rgb = np.repeat(gray_a[:, :, None], 3, 2)
    r = model(rgb, bboxes=boxes, verbose=False)[0]
    data = r.masks.data.cpu().numpy().astype(bool)
    scores = r.boxes.conf.cpu().numpy().tolist() if getattr(r, "boxes", None) is not None and len(r.boxes) else \
        [None] * len(data)
    if len(data) != len(boxes):
        raise RuntimeError(f"SAM returned {len(data)} masks for {len(boxes)} boxes")
    return [d for d in data], scores


def _yoloseg(model, gray_a, comps):
    rgb = np.repeat(gray_a[:, :, None], 3, 2)
    r = model.predict(rgb, conf=0.25, iou=0.7, imgsz=1024, retina_masks=True, max_det=150, verbose=False)[0]
    if r.masks is None:
        return [None] * len(comps), [None] * len(comps)
    pm = r.masks.data.cpu().numpy().astype(bool)
    pb = r.boxes.xyxy.cpu().numpy().tolist()
    pc = r.boxes.conf.cpu().numpy().tolist()
    pairs = sorted(((_box_iou(c["box"], b), i, j) for i, c in enumerate(comps) for j, b in enumerate(pb)),
                   reverse=True)
    used_i, used_j = set(), set()
    masks, scores = [None] * len(comps), [None] * len(comps)
    for iou, i, j in pairs:
        if iou < 0.5:
            break
        if i in used_i or j in used_j:
            continue
        used_i.add(i); used_j.add(j)
        masks[i], scores[i] = pm[j], pc[j]
    return masks, scores


def _resolve_overlaps(masks, comps):
    if not masks:
        return masks
    stack = np.stack(masks)
    multi = stack.sum(0) > 1
    if not multi.any():
        return masks
    ys, xs = np.nonzero(multi)
    best = np.full(len(xs), -1)
    bestd = np.full(len(xs), np.inf)
    for k, c in enumerate(comps):
        x1, y1, x2, y2 = c["box"]
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        sx, sy = max(x2 - x1, 1) / 2, max(y2 - y1, 1) / 2
        d = ((xs - cx) / sx) ** 2 + ((ys - cy) / sy) ** 2
        own = stack[k, ys, xs]
        upd = own & (d < bestd)
        best[upd], bestd[upd] = k, d[upd]
    for k in range(len(masks)):
        lose = stack[k, ys, xs] & (best != k)
        stack[k, ys[lose], xs[lose]] = False
    return [stack[k] for k in range(len(masks))]


def quality(mask, comp, gray_a, thr, overlap):
    """Quality indicators of one mask relative to its detector box."""
    x1, y1, x2, y2 = comp["box"]
    box_area = max(1, (x2 - x1) * (y2 - y1))
    area = int(mask.sum())
    q = {"area_px": area, "fill_ratio": round(area / box_area, 3), "overlap_resolved_px": int(overlap)}
    if area == 0:
        q.update(n_components=0, largest_cc_fraction=0.0, bbox_iou=0.0, dark_fraction=0.0, outside_box_fraction=0.0)
        return q, 0.0, "rejected", ["empty mask"]
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    areas = stats[1:, cv2.CC_STAT_AREA]
    mb = _mask_bbox(mask)
    inside = mask[y1:y2, x1:x2].sum()
    dark = float((gray_a[mask] < thr).mean())
    q.update(n_components=int(n - 1), largest_cc_fraction=round(float(areas.max() / areas.sum()), 3),
             bbox_iou=round(_box_iou(mb, comp["box"]), 3), dark_fraction=round(dark, 3),
             outside_box_fraction=round(1 - inside / area, 3))
    reasons = []
    if area < 30:
        reasons.append("area < 30 px")
    if q["fill_ratio"] < 0.15:
        reasons.append("fills < 15 % of its box")
    if q["fill_ratio"] > 0.95:
        reasons.append("fills > 95 % of its box (background leak)")
    if q["bbox_iou"] < 0.5:
        reasons.append("mask extent disagrees with the detected box (IoU < 0.5)")
    if q["largest_cc_fraction"] < 0.8:
        reasons.append("fragmented (largest component < 80 %)")
    if dark < 0.5:
        reasons.append("less than half of the mask is chromosome-dark")
    score = float(np.clip(min(q["bbox_iou"] / 0.8, 1.0) * min(q["largest_cc_fraction"], 1.0)
                          * min(dark / 0.8, 1.0) * (1.0 if 0.15 <= q["fill_ratio"] <= 0.95 else 0.4), 0, 1))
    status = "rejected" if reasons and (area < 30 or q["bbox_iou"] < 0.3) else \
        "low_quality" if reasons or score < 0.6 else "ok"
    return q, round(score, 3), status, reasons


def segment(gray, comps):
    """Returns (masks [full-image bool arrays], records [schema mask dicts without rle], mode, info)."""
    gray_a = np.asarray(gray)
    reg = registry()["segmentation"]
    raw, scores, source, info = None, None, "box-threshold", {}
    for name in reg.get("order", ["yolo-seg", "sam2", "box-threshold"]):
        if name == "box-threshold":
            break
        slot = SLOTS.get(name)
        if slot is None:
            continue
        try:
            model = slot.get()
        except Exception as e:                       # load failure: fall through to the next backend, report it
            info[f"{name}_error"] = str(e)
            continue
        if model is None:
            continue
        try:
            with slot.infer_lock:
                raw, scores = (_yoloseg if name == "yolo-seg" else _sam2)(model, gray_a, comps)
            source = name
            info["weights"] = slot.weights.name
            break
        except Exception as e:
            log.exception("%s failed; falling back", name)
            info[f"{name}_error"] = f"{type(e).__name__}: {e}"
            raw = None
    fallback, _ = _box_threshold(gray_a, comps)
    if raw is None:
        raw, scores = fallback, [None] * len(comps)
    n_fallback = 0
    masks = []
    for k, c in enumerate(comps):
        m = raw[k]
        if m is None:                                # yolo-seg found no matching instance for this box
            m = fallback[k]
            n_fallback += 1
        x1, y1, x2, y2 = c["box"]
        pad = 3
        clip = np.zeros_like(m)
        clip[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad] = True
        m = m & clip
        sub = (slice(max(0, y1 - pad), y2 + pad), slice(max(0, x1 - pad), x2 + pad))
        cm = np.zeros_like(m)
        cm[sub] = clean_mask(m[sub])
        masks.append(cm)
    before = [m.sum() for m in masks]
    if source != "box-threshold":
        masks = _resolve_overlaps(masks, comps)
    from ..models import portal
    thr = portal._otsu(gray_a)
    records = []
    for k, (m, c) in enumerate(zip(masks, comps)):
        q, score, status, reasons = quality(m, c, gray_a, thr, before[k] - m.sum())
        src = source if raw[k] is not None or source == "box-threshold" else "box-threshold"
        if scores[k] is not None:
            q["model_score"] = round(float(scores[k]), 3)
        bb = _mask_bbox(m) or c["box"]
        records.append({"box": bb, "rle": rle.encode(m[bb[1]:bb[3], bb[0]:bb[2]]), "area_px": int(m.sum()),
                        "source": src, "is_instance_segmentation": src != "box-threshold",
                        "quality": q, "quality_score": score, "status": status, "reject_reasons": reasons})
    info["boxes_without_instance_mask"] = n_fallback
    mode = {"yolo-seg": "trained", "sam2": "pretrained", "box-threshold": "heuristic"}[source]
    return masks, records, mode, source, info


def status():
    out = {}
    for name, slot in SLOTS.items():
        out[name] = slot.describe()
    return out
