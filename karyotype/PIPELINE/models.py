"""Model registry + shared helpers (deployment copy of the KaryoAI pipeline).

Weights live in karyotype/MODELS/ (paths in DEFAULT_REGISTRY are relative to karyotype/). MODELS/registry.json, if present,
overrides them; KARYO_ROOT overrides that base folder. Promoting a new checkpoint = editing the registry after it
passed the replacement gate.

_portal_core.py is a verbatim copy of the research repo's PORTAL/pipeline.py (image loader, error classes, model slot
and the exact crop recipe the classifier was trained with), so this folder does not need the rest of the repository.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(os.environ.get("KARYO_ROOT") or Path(__file__).resolve().parents[1])
REGISTRY = ROOT / "MODELS" / "registry.json"
DEFAULT_REGISTRY = {
    "detection": {"weights": "MODELS/detection/detector.pt", "config": "MODELS/detection/detector_config.json",
                  "name": "YOLOv8x single-class chromosome detector"},
    "classification": {"weights": "MODELS/classification/classifier.pt",
                       "name": "ConvNeXt-S 24-class chromosome classifier"},
    "segmentation": {"order": ["yolo-seg", "sam2", "box-threshold"],
                     "yolo-seg": {"weights": "MODELS/segmentation/yolo-seg/best.pt",
                                  "name": "YOLO-seg trained on SAM2 pseudo-masks"},
                     "sam2": {"weights": ["MODELS/segmentation/sam2/sam2.1_t.pt"],
                              "name": "SAM2.1 box-prompted (pretrained, not fine-tuned)"}},
}


def _load_portal():
    path = Path(__file__).resolve().parent / "_portal_core.py"
    spec = importlib.util.spec_from_file_location("karyo_portal_pipeline", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


portal = _load_portal()
PipelineError, InvalidImage, NoChromosomes, ModelUnavailable = (portal.PipelineError, portal.InvalidImage,
                                                                portal.NoChromosomes, portal.ModelUnavailable)
ModelSlot = portal.ModelSlot


def registry():
    reg = json.loads(json.dumps(DEFAULT_REGISTRY))
    if REGISTRY.exists():
        try:
            user = json.loads(REGISTRY.read_text())
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(reg.get(k), dict):
                    reg[k].update(v)
                else:
                    reg[k] = v
        except Exception:                                  # malformed registry: keep defaults, report in status
            reg["_registry_error"] = f"could not parse {REGISTRY}"
    return reg


def resolve(p):
    if isinstance(p, (list, tuple)):
        for q in p:
            r = resolve(q)
            if r.exists():
                return r
        return resolve(p[0]) if p else ROOT / "__missing__"
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


_SHA = {}


def sha256(path):
    path = Path(path)
    if not path.exists():
        return None
    key = (str(path), path.stat().st_mtime, path.stat().st_size)
    if key not in _SHA:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        _SHA[key] = h.hexdigest()
    return _SHA[key]
