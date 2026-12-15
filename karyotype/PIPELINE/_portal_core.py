"""Karyotype pipeline used by the portal:  image -> detection -> classification -> karyogram -> PDF.

Each stage is pluggable:
  * Detection     : YOLOv8x bounding-box detector at OUTPUT/segmentation.pt (needs `ultralytics`). Each chromosome is then
                    separated from the background by an intensity threshold inside its box. This is box detection plus
                    a per-box threshold, NOT instance segmentation.
                    Without weights: classical threshold + connected components ("demo").
  * Classification: TorchScript CNN (ConvNeXt-Small) at OUTPUT/classification.pt, applied to each chromosome crop.
                    Without weights: length-rank heuristic ("demo").
Classifier contract: TorchScript module, input (N,3,224,224) float, ImageNet-normalised,
output (N,24) logits in the order 1..22, X, Y.

Model loading is lazy, thread-safe (one load at a time per model, double-checked lock) and retryable: a failed load is
recorded (see /api/status) and retried after RETRY_AFTER_S seconds. If weights are present but fail to load or run,
ModelUnavailable is raised (HTTP 503) instead of silently producing demo output.
When a weights file is absent the stage runs in fallback ("demo") mode and the result says so; nothing is presented
as a trained prediction.
"""
import base64, datetime, io, json, logging, math, os, sys, threading, time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, UnidentifiedImageError

log = logging.getLogger("pipeline")

# ultralytics (imported lazily by the detector loader) must not pip-install packages or probe the internet from inside
# the web server. Without this, the first non-image upload after the detector loaded made ultralytics' patched
# Image.open try to `pip install pi-heif`. Explicit user settings still win (setdefault).
os.environ.setdefault("YOLO_AUTOINSTALL", "false")
os.environ.setdefault("YOLO_OFFLINE", "true")
_PIL_OPEN = Image.open


def _pil_open(fp):
    """Pillow's own Image.open, bypassing ultralytics' monkey-patch (which auto-installs pi-heif on unknown files)."""
    op = _PIL_OPEN
    mod = getattr(op, "__module__", "") or ""
    if mod.startswith("ultralytics"):
        op = getattr(sys.modules.get(mod), "_image_open", op)
    return op(fp)


def _find_root():
    """Project root holding OUTPUT/. KARYO_ROOT wins; otherwise the parent of this file's folder (the production
    layout PORTAL/pipeline.py), walking further up only if that folder has no OUTPUT/ (e.g. a patched copy)."""
    env = os.environ.get("KARYO_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parent
    for cand in (here.parent, *here.parent.parents):
        if (cand / "OUTPUT").is_dir():
            return cand
    return here.parent


ROOT = _find_root()
SEG_WEIGHTS = ROOT / "OUTPUT" / "segmentation.pt"
SEG_CONFIG = ROOT / "OUTPUT" / "segmentation_config.json"   # thresholds tuned by Segmentation.py
SEG_DEFAULTS = {"conf": 0.25, "iou": 0.7, "imgsz": 1024, "augment": False}
CLS_WEIGHTS = ROOT / "OUTPUT" / "classification.pt"
CLASSES = [str(i) for i in range(1, 23)] + ["X", "Y"]
AUTOSOMES = CLASSES[:22]
MAX_SIDE = 1400
MIN_SIDE = 32
RETRY_AFTER_S = float(os.environ.get("KARYO_MODEL_RETRY_S", "30"))
DETECTION_LABEL = "Detection (bounding boxes)"

CENTROMERE_NOTE = ("Unvalidated heuristic, not a measurement: position of the narrowest point of the width profile, "
                   "searched only within the central 20-80 % of the major axis, so acrocentric chromosomes cannot be "
                   "represented. Not shown in the UI table or the PDF; do not use it for interpretation.")
FIELD_NOTES = {
    "chromosomes[].centromere_index_experimental": CENTROMERE_NOTE,
    "images.detected": "Detection overlay: bounding boxes from the detector (not a segmentation mask).",
    "images.segmented": "Deprecated alias of images.detected, kept for backward compatibility.",
    "modes.Segmentation": "Deprecated alias of modes.Detection, kept for backward compatibility.",
    "count_flags": "Classes whose copy count differs from 2 per autosome / XX or XY. Informational, not a diagnosis.",
}

_seg_cfg = dict(SEG_DEFAULTS)


# ---------------------------------------------------------------- errors (mapped to HTTP status codes by server.py)
class PipelineError(Exception):
    """Error with a user-facing message and an HTTP status. Technical details go to the server log only."""
    status = 500

    def __init__(self, message, status=None):
        super().__init__(message)
        if status is not None:
            self.status = status


class InvalidImage(PipelineError):
    """Upload is not a decodable image (415), is corrupt/too small (422) or has too many pixels (413)."""
    status = 415


class NoChromosomes(PipelineError, ValueError):
    """Valid image, but nothing was detected (422). Still a ValueError for older callers."""
    status = 422


class ModelUnavailable(PipelineError):
    """Trained weights are present but the model could not be loaded or failed while running (503)."""
    status = 503


# ---------------------------------------------------------------- thread-safe, retryable model loading
class ModelSlot:
    """Holds one lazily loaded model.

    get():  model      -> loaded (loads at most once, even with many concurrent callers)
            None       -> weights file absent: caller uses its demo fallback
            raises ModelUnavailable -> the last load failed less than `retry_after` seconds ago, or this load failed.
    """
    _LEGACY = {"loaded": "trained", "not_loaded": "trained", "loading": "trained", "demo": "demo", "error": "error"}

    def __init__(self, key, label, weights, loader, retry_after=None, clock=time.monotonic):
        self.key, self.label, self.weights, self.loader = key, label, Path(weights), loader
        self.retry_after = RETRY_AFTER_S if retry_after is None else retry_after
        self.clock = clock
        self._lock = threading.Lock()            # guards loading
        self.infer_lock = threading.Lock()       # serialises inference: shared model objects are not thread-safe
        self.reset()

    def reset(self):
        with self._lock:
            self.model = None
            self.state = "not_loaded"
            self.error = None
            self.failed_at = None
            self.load_calls = 0

    def unavailable_message(self):
        return f"{self.label} model unavailable. Please try again later; /api/status shows the model state."

    def get(self):
        m = self.model
        if m is not None:                        # fast path, no lock
            return m
        with self._lock:
            if self.model is not None:           # loaded by another thread while we waited
                return self.model
            if not Path(self.weights).exists():
                self.state, self.error = "demo", None
                return None
            if self.state == "error" and self.failed_at is not None \
                    and self.clock() - self.failed_at < self.retry_after:
                raise ModelUnavailable(self.unavailable_message())
            self.state = "loading"
            self.load_calls += 1
            try:
                m = self.loader(Path(self.weights))
                if m is None:
                    raise RuntimeError("loader returned no model")
            except BaseException as e:
                self.error = f"{type(e).__name__}: {e}"
                self.failed_at = self.clock()
                self.state = "error"
                if not isinstance(e, Exception):
                    raise
                log.exception("%s model failed to load from %s", self.label, self.weights)
                raise ModelUnavailable(self.unavailable_message()) from e
            self.model, self.error, self.failed_at, self.state = m, None, None, "loaded"
            log.info("%s model loaded from %s", self.label, self.weights)
            return m

    def describe(self):
        state, fa = self.state, self.failed_at
        if state in ("not_loaded", "demo") and self.model is None:
            state = "not_loaded" if Path(self.weights).exists() else "demo"
        d = {"label": self.label, "state": state, "weights": Path(self.weights).name, "message": None}
        if state == "error":
            d["message"] = self.error
            d["retry_in_s"] = round(max(0.0, self.retry_after - (self.clock() - fa)), 1) if fa is not None else 0.0
        elif state == "demo":
            d["message"] = "Weights file not found; heuristic fallback in use (demo, not a trained model)."
        elif state == "not_loaded":
            d["message"] = "Weights found; the model loads on first use."
        elif state == "loading":
            d["message"] = "Model is loading."
        else:
            d["message"] = "Model loaded."
        return d

    def legacy(self, state):
        return self._LEGACY.get(state, "error")


def _load_detector(path):
    from ultralytics import YOLO
    model = YOLO(str(path))
    cfg = dict(SEG_DEFAULTS)
    if SEG_CONFIG.exists():
        try:
            c = json.loads(SEG_CONFIG.read_text())
            cfg.update({k: c[k] for k in SEG_DEFAULTS if k in c})
        except Exception as e:
            log.warning("could not read segmentation_config.json, using defaults: %s", e)
    _seg_cfg.clear()
    _seg_cfg.update(cfg)
    return model


def _load_classifier(path):
    import torch
    return torch.jit.load(str(path)).eval()


DETECTOR = ModelSlot("detection", DETECTION_LABEL, SEG_WEIGHTS, _load_detector)
CLASSIFIER = ModelSlot("classification", "Classification", CLS_WEIGHTS, _load_classifier)


def warm_up():
    """Load both models in the background at server start so status is real and the first request is not slower."""
    for slot in (DETECTOR, CLASSIFIER):
        try:
            slot.get()
        except ModelUnavailable:
            pass


# ---------------------------------------------------------------- helpers
def _font(size, bold=False):
    for p in (r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
              r"C:\Windows\Fonts\arial.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def to_data_url(img, fmt="PNG"):
    b = io.BytesIO()
    img.save(b, fmt)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(b.getvalue()).decode()


def status():
    """Real per-stage model state for /api/status and the portal's status pill.
    'segmentation' / 'classification' keep the legacy values (trained / demo, plus 'error')."""
    det, cls = DETECTOR.describe(), CLASSIFIER.describe()
    return {"segmentation": DETECTOR.legacy(det["state"]), "classification": CLASSIFIER.legacy(cls["state"]),
            "stages": {"detection": det, "classification": cls}}


def load_image(raw):
    if not raw:
        raise InvalidImage("The upload is empty.", 400)
    try:
        img = _pil_open(io.BytesIO(raw))
        img.load()
        img = ImageOps.exif_transpose(img)
    except Image.DecompressionBombError:
        raise InvalidImage("The image has too many pixels to process safely.", 413) from None
    except UnidentifiedImageError:
        raise InvalidImage("The upload is not a recognised image file. Supported formats: JPG, PNG, BMP, TIFF.",
                           415) from None
    except (OSError, SyntaxError, ValueError, EOFError, IndexError) as e:
        log.info("unreadable image: %s: %s", type(e).__name__, e)
        raise InvalidImage("The image file could not be read; it may be corrupt or truncated.", 422) from None
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")                  # transparent background -> white, not black
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        img = bg
    img = img.convert("L")
    if min(img.size) < MIN_SIDE:
        raise InvalidImage(f"The image is too small ({img.width} x {img.height}px). "
                           "Upload a metaphase spread image.", 422)
    if max(img.size) > MAX_SIDE:
        s = MAX_SIDE / max(img.size)
        img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    return img


# ---------------------------------------------------------------- detection
def _otsu(a):
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    p = hist / hist.sum()
    w = np.cumsum(p); m = np.cumsum(p * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        var = (m[-1] * w - m) ** 2 / (w * (1 - w))
    if np.isnan(var).all():                     # uniform image: no threshold exists (was an "All-NaN" ValueError)
        return int(a.min())
    return int(np.nanargmax(var))


def _components(mask):
    h, w = mask.shape
    flat = mask.ravel()
    seen = np.zeros(flat.size, bool)
    comps = []
    for s in np.flatnonzero(flat):
        if seen[s]:
            continue
        seen[s] = True
        q = deque([s]); pix = []
        while q:
            i = q.popleft(); pix.append(i)
            y, x = divmod(i, w)
            for dy in (-1, 0, 1):
                yy = y + dy
                if yy < 0 or yy >= h:
                    continue
                for dx in (-1, 0, 1):
                    xx = x + dx
                    if 0 <= xx < w:
                        j = yy * w + xx
                        if flat[j] and not seen[j]:
                            seen[j] = True; q.append(j)
        comps.append(np.array(pix))
    return comps


def _segment_classical(gray):
    g = gray.filter(ImageFilter.GaussianBlur(1.2))
    a = np.asarray(g)
    mask = a < _otsu(a)
    if mask.mean() > 0.5:                       # light chromosomes on dark background
        mask = ~mask
    m = Image.fromarray((mask * 255).astype(np.uint8))
    m = m.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))   # close small gaps
    mask = np.asarray(m) > 0
    h, w = mask.shape
    comps = _components(mask)
    if not comps:
        return []
    areas = np.array([len(c) for c in comps])
    big = areas[areas >= max(40, 0.2 * np.median(areas))]
    ref = float(np.median(big)) if len(big) else float(np.median(areas))
    out = []
    for c in comps:
        if len(c) < max(40, 0.2 * ref):
            continue
        ys, xs = np.divmod(c, w)
        out.append({"xs": xs, "ys": ys, "area": int(len(c)),
                    "box": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                    "conf": None, "cluster": bool(len(c) > 1.9 * ref)})
    return out


def _segment_yolo(gray):
    """Bounding-box detection (YOLOv8x) + an Otsu threshold inside each box. Not instance segmentation."""
    model = DETECTOR.get()                      # None -> no weights (demo); raises ModelUnavailable on load failure
    if model is None:
        return None
    try:
        with DETECTOR.infer_lock:
            r = model.predict(np.asarray(gray.convert("RGB")), conf=_seg_cfg["conf"], iou=_seg_cfg["iou"],
                              imgsz=_seg_cfg["imgsz"], augment=_seg_cfg["augment"], max_det=100, verbose=False)[0]
        boxes, confs = r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()
    except Exception as e:
        log.exception("detection model failed during inference")
        raise ModelUnavailable(f"{DETECTION_LABEL} model failed while processing this image. "
                               "Please try again later.") from e
    out = []
    a = np.asarray(gray); thr = _otsu(a)
    for b, c in zip(boxes, confs):
        x1, y1, x2, y2 = [int(round(v)) for v in b]
        x1, y1 = max(0, x1), max(0, y1); x2, y2 = min(gray.width, x2), min(gray.height, y2)
        if x2 - x1 < 3 or y2 - y1 < 3:
            continue
        sub = a[y1:y2, x1:x2]
        m = sub < thr if (a < thr).mean() <= 0.5 else sub >= thr
        ys, xs = np.nonzero(m)
        if len(xs) < 20:
            continue
        out.append({"xs": xs + x1, "ys": ys + y1, "area": int(len(xs)), "box": [x1, y1, x2, y2],
                    "conf": float(c), "cluster": False})
    return out


def segment(gray):
    """Detection stage (name kept for compatibility). Returns (objects, "trained" | "demo")."""
    res = _segment_yolo(gray)
    if res is not None:
        return res, "trained"
    return _segment_classical(gray), "demo"


detect = segment


# ---------------------------------------------------------------- features / crops
def _features(c):
    pts = np.stack([c["xs"], c["ys"]], 1).astype(float)
    ctr = pts.mean(0)
    ev, evec = np.linalg.eigh(np.cov((pts - ctr).T))
    u = evec[:, 1]                                      # major axis
    t = (pts - ctr) @ u
    length = float(t.max() - t.min()) + 1
    n = max(8, int(length))
    prof = np.bincount(np.minimum(((t - t.min()) / length * n).astype(int), n - 1), minlength=n).astype(float)
    prof = np.convolve(prof, np.ones(3) / 3, mode="same")
    lo, hi = int(n * 0.2), int(n * 0.8)
    pos = (lo + int(np.argmin(prof[lo:hi]))) / n if hi > lo else 0.5
    ci = min(pos, 1 - pos)                              # UNVALIDATED heuristic, see CENTROMERE_NOTE
    return {"length_px": round(length, 1), "area_px": c["area"], "centromere_index_experimental": round(ci, 3),
            "angle": math.degrees(math.atan2(u[1], u[0]))}


def _crop(gray, c, angle):
    x1, y1, x2, y2 = c["box"]
    sub = np.asarray(gray)[y1:y2, x1:x2]
    mm = np.zeros(sub.shape, np.uint8)
    mm[c["ys"] - y1, c["xs"] - x1] = 255
    mask = Image.fromarray(mm).filter(ImageFilter.MaxFilter(3))
    pad = 4
    img = Image.new("L", (sub.shape[1] + 2 * pad, sub.shape[0] + 2 * pad), 255)
    msk = Image.new("L", img.size, 0)
    img.paste(Image.fromarray(sub), (pad, pad)); msk.paste(mask, (pad, pad))
    rot = angle - 90                                    # make the major axis vertical
    img = img.rotate(rot, expand=True, fillcolor=255, resample=Image.BICUBIC)
    msk = msk.rotate(rot, expand=True, fillcolor=0, resample=Image.BICUBIC)
    out = Image.new("L", img.size, 255); out.paste(img, mask=msk)
    bb = msk.getbbox()
    return out.crop(bb) if bb else out


# ---------------------------------------------------------------- classification
def _classify_model(crops):
    model = CLASSIFIER.get()                    # None -> no weights (demo); raises ModelUnavailable on load failure
    if model is None:
        return None
    try:
        import torch
        xs = []
        for im in crops:
            s = 224 / max(im.size)
            r = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.BICUBIC)
            canvas = Image.new("L", (224, 224), 255)
            canvas.paste(r, ((224 - r.width) // 2, (224 - r.height) // 2))
            a = np.asarray(canvas.convert("RGB"), np.float32) / 255
            a = (a - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
            xs.append(torch.from_numpy(a.transpose(2, 0, 1).astype(np.float32)))
        with CLASSIFIER.infer_lock, torch.no_grad():
            p = torch.softmax(model(torch.stack(xs)), 1).numpy()
    except Exception as e:
        log.exception("classification model failed during inference")
        raise ModelUnavailable("Classification model failed while processing this image. "
                               "Please try again later.") from e
    return [(CLASSES[int(i)], float(p[k, i])) for k, i in enumerate(p.argmax(1))]


def _classify_heuristic(feats):
    """Rank by length -> pair groups 1..22. Centromere index / sex chromosomes are NOT resolved. Demo only."""
    order = np.argsort([-f["length_px"] for f in feats])
    n = len(order)
    res = [None] * n
    for rank, i in enumerate(order):
        grp = min(21, int(rank * 22 / max(n, 1)))
        res[i] = (CLASSES[grp], 0.0)
    return res


def classify(crops, feats):
    res = _classify_model(crops)
    if res is not None:
        return res, "trained"
    return _classify_heuristic(feats), "demo"


# ---------------------------------------------------------------- count flags (informational, never a diagnosis)
def count_flags(counts):
    """Compare per-class counts with the expected karyotype (2 per autosome; sex chromosomes XX or XY).
    Returns (flag texts, structured details). Deviations are review prompts: they are often caused by detection or
    classification errors and are never a diagnosis."""
    flags, details = [], []
    for c in AUTOSOMES:
        n = counts.get(c, 0)
        if n != 2:
            details.append({"class": c, "count": n, "expected": "2"})
            flags.append(f"Class {c}: {n} {'copy' if n == 1 else 'copies'} (expected 2)"
                         + (" - missing." if n == 0 else "."))
    nx, ny = counts.get("X", 0), counts.get("Y", 0)
    if (nx, ny) not in ((2, 0), (1, 1)):
        details.append({"class": "X", "count": nx, "expected": "XX or XY"})
        details.append({"class": "Y", "count": ny, "expected": "XX or XY"})
        flags.append(f"Sex chromosomes: {nx} X and {ny} Y (expected XX or XY).")
    for lab in sorted(set(counts) - set(CLASSES)):
        details.append({"class": lab, "count": counts[lab], "expected": "0"})
        flags.append(f"Unexpected label '{lab}': {counts[lab]} object(s).")
    return flags, details


# ---------------------------------------------------------------- rendering
PALETTE = ["#0f766e", "#b45309", "#1d4ed8", "#be123c", "#6d28d9", "#15803d", "#a16207", "#0e7490"]
KARYO_ROWS = [["1", "2", "3", "4", "5"], ["6", "7", "8", "9", "10", "11", "12"],
              ["13", "14", "15", "16", "17", "18"], ["19", "20", "21", "22", "X", "Y"]]
KARYO_PER_LINE = 4          # min copies per line in one class cell; further copies wrap onto overflow lines
PDF_TABLE_COLUMNS = [("#", 0), ("Class", 90), ("Length px", 240), ("Confidence", 430), ("Note", 640)]


def draw_detections(gray, comps, labels):
    img = gray.convert("RGB")
    d = ImageDraw.Draw(img)
    f = _font(max(11, gray.width // 55), True)
    for i, (c, lab) in enumerate(zip(comps, labels)):
        col = "#d97706" if c["cluster"] else PALETTE[i % len(PALETTE)]
        d.rectangle(c["box"], outline=col, width=2)
        d.text((c["box"][0] + 1, max(0, c["box"][1] - f.size - 1)), f"{i + 1}", fill=col, font=f)
    return img


def draw_classified(gray, comps, labels):
    """Final output: same boxes, coloured and labelled by predicted chromosome class."""
    img = gray.convert("RGB")
    d = ImageDraw.Draw(img)
    f = _font(max(13, gray.width // 45), True)
    for c, lab in zip(comps, labels):
        col = PALETTE[CLASSES.index(lab) % len(PALETTE)] if lab in CLASSES else "#475569"
        x1, y1, x2, y2 = c["box"]
        d.rectangle(c["box"], outline=col, width=2)
        tw = d.textlength(lab, font=f)
        ty = y1 - f.size - 4 if y1 - f.size - 4 >= 0 else y1
        d.rectangle([x1, ty, x1 + tw + 8, ty + f.size + 4], fill=col)
        d.text((x1 + 4, ty), lab, fill="white", font=f)
    return img


def karyogram_layout(crops, labels):
    """Place EVERY crop (none dropped). All crops share one scale so lengths stay comparable; a class cell widens to
    fit up to KARYO_PER_LINE copies and wraps further copies onto extra lines (the row grows taller).
    Returns {"size": (W, H), "scale", "placements": [(x, y, w, h) per crop], "cells": [...]}."""
    target, gap, gap_v, pad_l, pad_r, lab_h, M, base_w = 110, 8, 10, 18, 14, 44, 24, 120
    by = {}
    for i, lab in enumerate(labels):
        by.setdefault(str(lab), []).append(i)
    rows = [list(r) for r in KARYO_ROWS]
    known = {c for r in rows for c in r}
    extra = [lab for lab in by if lab not in known]
    if extra:
        rows.append(extra)                              # defensive: unexpected labels are still drawn
    maxh = max((im.height for im in crops), default=60)
    sc = min(1.6, target / max(maxh, 1))
    sizes = [(max(1, round(im.width * sc)), max(1, round(im.height * sc))) for im in crops]
    placements = [None] * len(crops)
    cells = []
    width, y = M * 2 + base_w * 7, M
    for row in rows:
        specs = []
        for name in row:
            idx = by.get(name, [])
            per = max(KARYO_PER_LINE, math.ceil(math.sqrt(len(idx))))      # many copies -> wider, not just taller
            lines = [idx[k:k + per] for k in range(0, len(idx), per)] or [[]]
            lw = max(sum(sizes[i][0] for i in ln) + gap * max(0, len(ln) - 1) for ln in lines)
            specs.append((name, idx, lines, max(base_w, lw + pad_l + pad_r)))
        row_h = max(len(s[2]) for s in specs) * (target + gap_v) - gap_v + lab_h
        x = M
        for name, idx, lines, cw in specs:
            base = y + row_h - lab_h                    # baseline of the last line; labels align across the row
            for li, ln in enumerate(lines):
                ly = base - (len(lines) - 1 - li) * (target + gap_v)
                xx = x + pad_l
                for i in ln:
                    w, h = sizes[i]
                    placements[i] = (xx, ly - h, w, h)
                    xx += w + gap
            cells.append({"name": name, "x": x, "y": y, "w": cw, "h": row_h, "baseline": base, "count": len(idx)})
            x += cw
        width = max(width, x + M)
        y += row_h
    return {"size": (width, y + M + 20), "scale": sc, "placements": placements, "cells": cells}


def draw_karyogram(crops, labels, highlight=None):
    """Chromosomes grouped by predicted class (no homologue pairing). Classes in `highlight` (copy count differs from
    expected) get an amber label with the count in brackets."""
    lay = karyogram_layout(crops, labels)
    W, H = lay["size"]
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    fb = _font(16, True)
    for im, (x, y, w, h) in zip(crops, lay["placements"]):
        img.paste(im.resize((w, h), Image.BICUBIC).convert("RGB"), (x, y))
    highlight = set(highlight or ())
    for c in lay["cells"]:
        x0, cw, base = c["x"], c["w"], c["baseline"]
        hot = c["name"] in highlight
        text = f"{c['name']} ({c['count']})" if hot else c["name"]
        tw = d.textlength(text, font=fb)
        d.text((x0 + cw / 2 - tw / 2 - 6, base + 4), text, fill="#b45309" if hot else "#334155", font=fb)
        d.line([(x0 + 10, base + 2), (x0 + cw - 14, base + 2)], fill="#f59e0b" if hot else "#cbd5e1",
               width=2 if hot else 1)
    if highlight:
        d.text((24, H - 24), "Amber label: copy count (in brackets) differs from expected. "
                             "Informational only, not a diagnosis.", fill="#b45309", font=_font(13))
    return img


def _wrap(d, text, font, maxw):
    lines, cur = [], ""
    for word in str(text).split():
        t = f"{cur} {word}".strip()
        if not cur or d.textlength(t, font=font) <= maxw:
            cur = t
        else:
            lines.append(cur); cur = word
    if cur:
        lines.append(cur)
    return lines


def build_pdf(name, summary, det_img, cls_img, karyo, rows, modes, flags=()):
    W, H, M = 1240, 1754, 90
    ft, fh, fb, fs = _font(46, True), _font(28, True), _font(22), _font(18)
    pages = []

    def page(title):
        p = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(p)
        d.rectangle([0, 0, W, 14], fill="#2f7f86")
        d.text((M, 50), title, fill="#111827", font=ft)
        d.text((M, 112), f"File: {name}   |   Generated: {datetime.datetime.now():%Y-%m-%d %H:%M}", fill="#64748b", font=fs)
        d.text((M, H - 60), "Research prototype. Not a validated diagnostic device; results require review by a qualified cytogeneticist.",
               fill="#94a3b8", font=_font(16))
        pages.append(p)
        return p, d

    def fit(im, maxw, maxh):
        s = min(maxw / im.width, maxh / im.height, 2.0)
        return im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)

    p, d = page("Karyotype Analysis Report")
    y = 170
    d.text((M, y), "Summary", fill="#2f7f86", font=fh); y += 50
    for k, v in summary:
        d.text((M, y), f"{k}:", fill="#475569", font=fb); d.text((M + 430, y), str(v), fill="#111827", font=fb); y += 38
    for k, v in modes.items():
        d.text((M, y), f"{k} stage:", fill="#475569", font=fb)
        d.text((M + 430, y), "trained model" if v == "trained" else "DEMO (heuristic, not a trained model)",
               fill="#111827" if v == "trained" else "#b45309", font=fb); y += 38
    y += 20
    d.text((M, y), f"1. {DETECTION_LABEL}", fill="#2f7f86", font=fh); y += 46
    g = fit(det_img, W - 2 * M, 520); p.paste(g, (M, y)); y += g.height + 30
    d.text((M, y), "2. Classification (final output)", fill="#2f7f86", font=fh); y += 46
    g = fit(cls_img, W - 2 * M, 520); p.paste(g, (M, y))

    p, d = page("Karyogram")
    g = fit(karyo, W - 2 * M, 900); p.paste(g, (M, 180))
    y = 180 + g.height + 50
    if flags:
        d.text((M, y), "Review flags (informational only, not a diagnosis)", fill="#2f7f86", font=fh); y += 46
        for fl in flags:
            for i, line in enumerate(_wrap(d, fl, fs, W - 2 * M - 30)):
                if y > H - 120:
                    p, d = page("Review flags (cont.)"); y = 180
                d.text((M + (0 if i == 0 else 20), y), ("- " if i == 0 else "") + line, fill="#111827", font=fs)
                y += 28
        y += 24
    if y > H - 220:
        p, d = page("Chromosome table"); y = 180
    d.text((M, y), "Chromosome table", fill="#2f7f86", font=fh); y += 50
    for cx, cy in PDF_TABLE_COLUMNS:
        d.text((M + cy, y), cx, fill="#475569", font=_font(20, True))
    y += 36
    for r in rows:
        if y > H - 120:
            p, d = page("Chromosome table (cont.)"); y = 180
        vals = [r["id"], r["class"], r["length_px"],
                "-" if r["confidence"] is None else f"{r['confidence']:.2f}", r["note"]]
        for (_, cy), v in zip(PDF_TABLE_COLUMNS, vals):
            d.text((M + cy, y), str(v), fill="#111827", font=fs)
        y += 30
    b = io.BytesIO()
    pages[0].save(b, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    return b.getvalue()


# ---------------------------------------------------------------- orchestration
def run(raw, filename="upload"):
    gray = load_image(raw)
    comps, seg_mode = segment(gray)
    if not comps:
        raise NoChromosomes("No chromosomes were detected. Upload a metaphase spread image with dark chromosomes on a light background.")
    feats = [_features(c) for c in comps]
    crops = [_crop(gray, c, f["angle"]) for c, f in zip(comps, feats)]
    cls, cls_mode = classify(crops, feats)
    labels = [c for c, _ in cls]

    n = len(comps)
    counts = {}
    for l in labels:
        counts[l] = counts.get(l, 0) + 1
    cflags, cdetails = count_flags(counts)
    flags = []
    if n != 46:
        flags.append(f"{n} objects detected (a normal human cell has 46). This may be a numerical abnormality, "
                     "overlapping/touching chromosomes, or a detection error.")
    if any(c["cluster"] for c in comps):
        flags.append("Some objects look like touching/overlapping chromosomes and may be merged.")
    if "demo" in (seg_mode, cls_mode):
        flags.append("Demo mode: trained weights not found in OUTPUT/. Class labels are heuristic and unreliable.")
    if cflags:
        flags.append("Per-class counts differ from the expected karyotype (2 per autosome; XX or XY) as listed below. "
                     "These are informational review prompts, often caused by detection or classification errors, "
                     "and are not a diagnosis.")
        flags.extend(cflags)

    rows = []
    for i, (c, f, (lab, p)) in enumerate(zip(comps, feats, cls)):
        rows.append({"id": i + 1, "class": lab, "confidence": None if cls_mode == "demo" else round(p, 3),
                     "length_px": f["length_px"], "centromere_index_experimental": f["centromere_index_experimental"],
                     "box": c["box"], "note": "possible cluster" if c["cluster"] else ""})
    det = draw_detections(gray, comps, labels)
    karyo = draw_karyogram(crops, labels, highlight={d["class"] for d in cdetails})
    classified = draw_classified(gray, comps, labels)
    modes = {"Detection": seg_mode, "Classification": cls_mode, "Segmentation": seg_mode}
    summary = [("Chromosomes detected", n), ("Expected (normal)", 46),
               ("Image size", f"{gray.width} x {gray.height}px"),
               ("Flags", len(flags))]
    pdf = build_pdf(filename, summary, det, classified, karyo, rows,
                    {DETECTION_LABEL: seg_mode, "Classification": cls_mode}, flags)
    det_url = to_data_url(det)
    return {
        "filename": filename, "detected": n, "expected": 46, "modes": modes, "flags": flags,
        "count_flags": cdetails, "class_counts": counts, "chromosomes": rows, "field_notes": FIELD_NOTES,
        "images": {"detected": det_url, "segmented": det_url, "classified": to_data_url(classified),
                   "karyotype": to_data_url(karyo)},
    }, pdf
