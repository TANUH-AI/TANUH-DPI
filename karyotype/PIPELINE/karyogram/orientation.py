"""Chromosome orientation for the karyogram: p arm up, q arm down.

Where the centromere estimate exists the shorter arm is p (done in morphology.centreline.analyse). Many chromosomes
have no usable centromere estimate (about half in real cells), so their strip has an arbitrary direction. For those the
direction is chosen from the evidence below, combined as log-odds:
  1. class model: per class, a ridge-logistic model on the antisymmetric part of the band + width profile
     (profile minus its reverse). It was fitted on training images, using chromosomes of that class whose centromere
     was estimated as the direction reference (`MODELS/karyogram/orientation_templates.json`).
  2. homologue partner: a pair is drawn in the same direction when its two profiles agree (correlation in the stored
     direction minus the reversed one); jointly inferred with the class evidence of both members.
  3. centromere: 'estimated' fixes the direction; 'uncertain' adds weak evidence (more when the arms are unequal).
This is an image-based estimate, NOT a validated orientation: the reference direction is itself the unvalidated
centromere rule. Each decision carries its source and a confidence; low-confidence guesses are flagged for review.

Rebuild / check:  python EVALUATION/karyogram/orientation_eval.py build|eval|test
"""
import json
import os
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
# Learned from the training data, so it is a model file: kept out of git with the weights (MODELS/, models.sha256).
TEMPLATE_FILE = Path(os.environ.get("KARYO_ROOT") or HERE.parents[1]) / "MODELS" / "karyogram" / "orientation_templates.json"
N = 64
CEN_EST = 8.0               # log-odds of an estimated centromere's direction
LOW_CONF = 0.75             # probability below which the direction is flagged as a guess
_MODEL = None


def _z(v):
    v = np.asarray(v, float)
    if v.size != N or not np.isfinite(v).all():
        return None
    s = v.std()
    return (v - v.mean()) / s if s > 1e-6 else None


def feature(band, width):
    """Concatenated z-scored band and width profile, or None when a profile is degenerate."""
    b, w = _z(band), _z(width)
    if b is None or w is None:
        return None
    return np.concatenate([b, w])


def flip(v):
    return np.concatenate([v[:N][::-1], v[N:][::-1]])


def corr(a, b):
    return float(np.dot(a, b) / len(a))


def model():
    """{'w': {label: np.array(2N)}, 'n': {label: int}, 'kappa': float} or empty when the file is missing."""
    global _MODEL
    if _MODEL is None:
        try:
            raw = json.loads(TEMPLATE_FILE.read_text(encoding="utf-8"))
            _MODEL = {"w": {k: np.asarray(v["w"], float) for k, v in raw["classes"].items()},
                      "n": {k: int(v["n"]) for k, v in raw["classes"].items()},
                      "kappa": float(raw.get("kappa", 2.0)), "alpha": float(raw.get("alpha", 1.0))}
        except (OSError, ValueError, KeyError):
            _MODEL = {"w": {}, "n": {}, "kappa": 2.0, "alpha": 1.0}
    return _MODEL


def class_logit(label, v):
    """Log-odds that the profile as stored runs p -> q for this class (0 = no information)."""
    m = model()
    w = m["w"].get(label)
    if w is None or v is None or m["n"].get(label, 0) < 30:
        return 0.0
    return float(m["alpha"] * np.dot(w, v - flip(v)))


def centromere_logit(cen):
    if cen.get("status") == "estimated":
        return CEN_EST
    if cen.get("status") == "uncertain" and cen.get("t") is not None:
        return min(2.0, 0.5 + 4.0 * abs(cen["t"] - 0.5))
    return 0.0


def _sigma(x):
    return 1.0 / (1.0 + np.exp(-x))


def decide(chromosomes, pairs):
    """chromosomes: active chromosome dicts (label in classification.label; profiles, centromere, straightened in
    morphology). Returns {id: {"flip": bool, "source": str, "confidence": float, "t_display": float | None}}.
    flip = reverse the straightened strip (rotate 180 deg) so that p is at the top. confidence = probability that the
    chosen direction agrees with the centromere/class evidence (0.5 = no evidence)."""
    by = {c["id"]: c for c in chromosomes}
    feats = {c["id"]: feature(c["morphology"].get("band_profile", []), c["morphology"].get("width_profile", []))
             for c in chromosomes}
    L, parts = {}, {}
    for cid, c in by.items():
        cen = c["morphology"]["centromere"]
        lc = centromere_logit(cen)
        lt = class_logit(c["classification"]["label"], feats[cid])
        L[cid] = lc + lt
        parts[cid] = (lc, lt)
    post = {cid: float(_sigma(l)) for cid, l in L.items()}           # P(stored direction is p -> q)
    used_partner = set()
    for p in pairs:
        a, b = p["members"]
        if a not in by or b not in by or feats[a] is None or feats[b] is None:
            continue
        k = corr(feats[a], feats[b]) - corr(feats[a], flip(feats[b]))     # > 0: stored the same way round
        K = model()["kappa"] * k
        # exact posterior over the 4 joint states (oa, ob) in {+1, -1}
        lw = {(oa, ob): oa * L[a] / 2 + ob * L[b] / 2 + oa * ob * K / 2 for oa in (1, -1) for ob in (1, -1)}
        mx = max(lw.values())
        z = sum(np.exp(v - mx) for v in lw.values())
        pa = sum(np.exp(v - mx) for (oa, ob), v in lw.items() if oa == 1) / z
        pb = sum(np.exp(v - mx) for (oa, ob), v in lw.items() if ob == 1) / z
        post[a], post[b] = float(pa), float(pb)
        used_partner |= {a, b}
    out = {}
    for cid, c in by.items():
        cen = c["morphology"]["centromere"]
        p = post[cid]
        do_flip = p < 0.5
        conf = max(p, 1 - p)
        lc, lt = parts[cid]
        if cen.get("status") == "estimated":
            do_flip, conf, source = False, 0.95, "centromere"
        elif conf <= 0.5 + 1e-9:
            source = "none"
        elif lc >= 1.0 and lc >= abs(lt):
            source = "centromere"
        elif abs(lt) >= 0.5:
            source = "class model"
        elif cid in used_partner:
            source = "partner"
        else:
            source = "none"
        t = cen.get("t")
        td = None if t is None else (1 - t if do_flip else t)
        out[cid] = {"flip": bool(do_flip), "source": source, "confidence": round(float(conf), 3),
                    "t_display": None if td is None else round(float(td), 3)}
    return out
