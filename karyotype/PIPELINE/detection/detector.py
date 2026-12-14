"""Chromosome detection (bounding boxes). Weights from the model registry (default: deployed legacy YOLOv8x).

Each detected box is turned into the classifier's input component exactly like production (PORTAL/pipeline.py
_segment_yolo: global Otsu threshold applied inside the box), because the classifier was trained on crops made that
way. These per-box threshold pixels are NOT the instance masks; instance masks come from PIPELINE.segmentation.
Without detector weights the classical threshold + connected-components fallback runs ("demo").
"""
import json
import logging

import numpy as np

from ..models import portal, ModelSlot, ModelUnavailable, registry, resolve

log = logging.getLogger("pipeline.detection")
LABEL = "Detection (bounding boxes)"
_cfg = {"conf": 0.45, "iou": 0.7, "imgsz": 1024, "augment": False}


def _load(path):
    from ultralytics import YOLO
    model = YOLO(str(path))
    reg = registry()["detection"]
    cfgp = resolve(reg.get("config", "")) if reg.get("config") else None
    if cfgp and cfgp.exists():
        try:
            c = json.loads(cfgp.read_text())
            _cfg.update({k: c[k] for k in ("conf", "iou", "imgsz", "augment") if k in c})
        except Exception as e:
            log.warning("detector config unreadable, defaults used: %s", e)
    return model


SLOT = ModelSlot("detection", LABEL, resolve(registry()["detection"]["weights"]), _load)


def components_from_boxes(gray, boxes, confs):
    """Production recipe (identical to PORTAL/pipeline.py _segment_yolo post-processing)."""
    out = []
    a = np.asarray(gray)
    thr = portal._otsu(a)
    dark_bg = (a < thr).mean() <= 0.5
    for b, c in zip(boxes, confs):
        x1, y1, x2, y2 = [int(round(v)) for v in b]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(gray.width, x2), min(gray.height, y2)
        if x2 - x1 < 3 or y2 - y1 < 3:
            continue
        sub = a[y1:y2, x1:x2]
        m = sub < thr if dark_bg else sub >= thr
        ys, xs = np.nonzero(m)
        if len(xs) < 20:
            continue
        out.append({"xs": xs + x1, "ys": ys + y1, "area": int(len(xs)), "box": [x1, y1, x2, y2],
                    "conf": None if c is None else float(c), "cluster": False})
    return out


def detect(gray):
    """Returns (components, mode, info). mode: "trained" | "demo"."""
    model = SLOT.get()
    if model is None:
        comps = portal._segment_classical(gray)
        return comps, "demo", {"model": None, "note": "no detector weights; classical threshold fallback"}
    # One prediction at a lower confidence: boxes >= the tuned threshold are exactly the production set (greedy NMS
    # never lets a lower-scored box suppress a higher one); the sub-threshold boxes are kept only as evidence for
    # the abnormality checks ("a chromosome may have been missed here"), never as detections.
    low = min(SUBTHRESHOLD_CONF, _cfg["conf"])
    try:
        with SLOT.infer_lock:
            r = model.predict(np.asarray(gray.convert("RGB")), conf=low, iou=_cfg["iou"],
                              imgsz=_cfg["imgsz"], augment=_cfg["augment"], max_det=150, verbose=False)[0]
        boxes, confs = r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()
    except Exception as e:
        log.exception("detector failed during inference")
        raise ModelUnavailable(f"{LABEL} model failed while processing this image. Please try again later.") from e
    keep = confs >= _cfg["conf"]
    sub = [{"box": [round(float(v), 1) for v in b], "conf": round(float(c), 3)}
           for b, c in zip(boxes[~keep], confs[~keep])]
    acc_boxes = boxes[keep]
    sub = [s for s in sub if all(_iou(s["box"], b) < 0.5 for b in acc_boxes)]   # not a duplicate of a kept box
    return components_from_boxes(gray, acc_boxes, confs[keep]), "trained", \
        {"thresholds": dict(_cfg), "subthreshold": sub, "subthreshold_conf": low}


SUBTHRESHOLD_CONF = 0.20


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0
