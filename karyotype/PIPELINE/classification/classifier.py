"""24-class chromosome classification (1-22, X, Y) on production-recipe crops.

Returns the full probability vector per chromosome (needed by pairing / abnormality confidence) and, when the
TorchScript module exposes features/avgpool (torchvision ConvNeXt), a 768-d embedding used as a pairing cue.
Preprocessing is identical to PORTAL/pipeline.py _classify_model (224 canvas, white background, ImageNet norm).
Without weights: length-rank heuristic ("demo"; no probabilities).
"""
import logging

import numpy as np
from PIL import Image

from ..models import ModelSlot, ModelUnavailable, registry, resolve
from ..schema import CLASSES

log = logging.getLogger("pipeline.classification")


def _load(path):
    import torch
    return torch.jit.load(str(path)).eval()


SLOT = ModelSlot("classification", "Classification", resolve(registry()["classification"]["weights"]), _load)


def preprocess(crops):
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
    return torch.stack(xs)


_DECOMPOSE = {}


def _forward(model, x):
    """(logits, embedding|None). Uses features -> avgpool -> classifier when that decomposition reproduces
    model(x) (checked once per model on the first batch), so the embedding costs no second forward pass."""
    import torch
    key = id(model)
    if key not in _DECOMPOSE:
        try:
            pooled = model.avgpool(model.features(x[:2]))
            ok = torch.allclose(model.classifier(pooled), model(x[:2]), atol=1e-4)
        except Exception:
            ok = False
        _DECOMPOSE[key] = ok
    if _DECOMPOSE[key]:
        pooled = model.avgpool(model.features(x))
        return model.classifier(pooled), pooled.flatten(1).numpy()
    return model(x), None


def classify(crops, feats):
    """Returns (probs (N,24) | None, labels [str], embeddings (N,D) | None, mode)."""
    model = SLOT.get()
    if model is None:
        order = np.argsort([-f["length_px"] for f in feats])
        labels = [None] * len(feats)
        for rank, i in enumerate(order):
            labels[i] = CLASSES[min(21, int(rank * 22 / max(len(feats), 1)))]
        return None, labels, None, "demo"
    try:
        import torch
        x = preprocess(crops)
        with SLOT.infer_lock, torch.no_grad():
            logits, emb = _forward(model, x)
            p = torch.softmax(logits, 1).numpy()
    except Exception as e:
        log.exception("classifier failed during inference")
        raise ModelUnavailable("Classification model failed while processing this image. "
                               "Please try again later.") from e
    return p, [CLASSES[int(i)] for i in p.argmax(1)], emb, "trained"
