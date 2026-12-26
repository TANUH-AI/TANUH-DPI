"""End-to-end orchestration: image -> detection -> instance masks -> classification -> centreline / centromere /
morphology -> putative homologue pairing -> karyogram placement -> numerical / structural-candidate checks -> report.

    sess = analyze(raw_bytes, filename)     # Session
    sess.result                             # schema dict (PIPELINE/schema.py), incl. "images" data URLs
    sess.apply([{"op": "relabel", "id": 5, "value": "21"}, ...])   # manual corrections; re-runs pairing onward
    sess.pdf(); sess.karyogram_png(); sess.export()                # export() = result without images

Everything stays in memory (no upload is written to disk).
"""
import copy
import datetime
import hashlib
import io
import logging

import numpy as np
from PIL import Image, ImageDraw

from . import schema
from .abnormality import checks
from .classification import classifier
from .detection import detector
from .karyogram import orientation, placement
from .models import (portal, registry, resolve, sha256, PipelineError, InvalidImage, NoChromosomes,  # noqa: F401
                     ModelUnavailable)
from .morphology import centreline
from .pairing import engine
from .report import docx as docx_report
from .report import draft as draft_report
from .report import pdf as pdf_report
from .segmentation import instances

log = logging.getLogger("pipeline.run")
CLASSES = schema.CLASSES
SEG_NOTE = {"yolo-seg": "AI-generated instance masks (YOLO-seg trained on SAM2 pseudo-masks; not expert-verified)",
            "sam2": "AI-generated instance masks (pretrained SAM2 prompted with detector boxes; not expert-verified)",
            "box-threshold": "box-constrained threshold masks (fallback; NOT instance segmentation)"}
PALETTE = ["#0f766e", "#b45309", "#1d4ed8", "#be123c", "#6d28d9", "#15803d", "#a16207", "#0e7490"]
LIMITATIONS = [
    "Detector and classifier were trained on public datasets (Taichung 24-class set); performance on laboratory "
    "images has not been measured against expert labels.",
    "Centromere positions, centromeric index and morphology classes are estimated from mask geometry (width "
    "constriction) and are not validated against expert annotations.",
    "Homologue pairs are putative: same predicted class plus length / centromere / banding-profile / appearance "
    "similarity; true homology cannot be established from one image.",
    "Structural findings are geometry-based candidates only; G-band level structural analysis is not implemented "
    "or validated.",
    "Numerical findings in a single cell can be caused by detection or classification errors, overlapping "
    "chromosomes or a broken spread; several cells must be analysed before any conclusion.",
]


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _strip(o):
    """Drop internal keys (leading underscore) and numpy types for JSON."""
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_strip(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return o


def status():
    reg = registry()
    det, cls = detector.SLOT.describe(), classifier.SLOT.describe()
    seg = instances.status()
    seg_order = reg["segmentation"].get("order", [])
    active = next((n for n in seg_order if n == "box-threshold" or seg.get(n, {}).get("state") in
                   ("loaded", "not_loaded", "loading")), "box-threshold")
    out = {"stages": {
        "detection": {**det, "mode": "trained" if det["state"] != "demo" else "demo",
                      "model": reg["detection"].get("name")},
        "segmentation": {"state": seg.get(active, {}).get("state", "heuristic"), "label": "Masks",
                         "mode": {"yolo-seg": "trained", "sam2": "pretrained"}.get(active, "heuristic"),
                         "model": reg["segmentation"].get(active, {}).get("name") if active != "box-threshold"
                         else None, "message": SEG_NOTE[active], "backends": seg},
        "classification": {**cls, "mode": "trained" if cls["state"] != "demo" else "demo",
                           "model": reg["classification"].get("name")},
        "morphology": {"state": "ready", "mode": "heuristic", "model": None, "message": centreline.METHOD},
        "pairing": {"state": "ready", "mode": "heuristic", "model": None, "message": "rule-based compatibility"},
        "karyogram": {"state": "ready", "mode": "heuristic", "model": None, "message": "standard ISCN order, p arm up"},
        "abnormality": {"state": "ready", "mode": "heuristic", "model": None, "message": "count + geometry checks"},
    }}
    if "_registry_error" in reg:
        out["registry_error"] = reg["_registry_error"]
    return out


def warm_up():
    for slot in (detector.SLOT, classifier.SLOT):
        try:
            slot.get()
        except ModelUnavailable:
            pass


class Session:
    def __init__(self, filename, gray, comps, masks, mask_records, morph, probs, labels, emb, crops_k, crops_cls,
                 stages, det_info, seg_info, raw_sha):
        self.filename, self.gray, self.comps, self.masks = filename, gray, comps, masks
        self.crops_k, self.crops_cls = crops_k, crops_cls
        self.stages, self.det_info, self.seg_info, self.raw_sha = stages, det_info, seg_info, raw_sha
        self.corrections = []
        self.base = []
        for i, c in enumerate(comps):
            cid = i + 1
            p = probs[i] if probs is not None else None
            lab = labels[i]
            top = sorted(enumerate(p), key=lambda t: -t[1])[:3] if p is not None else []
            rec = {"id": cid, "box": [int(v) for v in c["box"]], "det_conf": None if c["conf"] is None
                   else round(float(c["conf"]), 3),
                   "mask": mask_records[i],
                   "classification": {"label": lab, "confidence": None if p is None else round(float(p.max()), 4),
                                      "top3": [[CLASSES[j], round(float(v), 4)] for j, v in top],
                                      "probs": None if p is None else [round(float(v), 5) for v in p],
                                      "source": "model" if p is not None else "heuristic",
                                      "model_label": lab},
                   "morphology": morph[i],
                   "pair": {"pair_id": None, "partner_id": None, "role": "unpaired", "status": "unpaired"},
                   "karyogram": {"cell": lab, "slot": 0}, "flags": [],
                   "provenance": {"ai_generated": True, "human_verified": False, "edited_fields": []},
                   "_embedding": None if emb is None else emb[i],
                   "_oriented": morph[i].get("straightened", False)
                   and morph[i]["centromere"]["status"] in ("estimated", "uncertain")}
            self.base.append(rec)
        self.result = None
        self._images = {}
        self._recompute()

    # ------------------------------------------------------------------ corrections
    def apply(self, corrections):
        if not isinstance(corrections, list):
            raise ValueError("corrections must be a list")
        ids = {c["id"] for c in self.base}
        trial = list(self.corrections)
        for c in corrections:
            if not isinstance(c, dict) or c.get("op") not in ("relabel", "pair", "unpair", "delete", "restore",
                                                              "verify", "unverify"):
                raise ValueError(f"invalid correction {c!r}")
            if c["op"] == "pair":
                pid = c.get("ids")
                if not (isinstance(pid, list) and len(pid) == 2 and pid[0] != pid[1] and set(pid) <= ids):
                    raise ValueError("pair needs two distinct existing chromosome ids")
            elif c.get("id") not in ids:
                raise ValueError(f"unknown chromosome id {c.get('id')!r}")
            if c["op"] == "relabel" and c.get("value") not in CLASSES:
                raise ValueError(f"label must be one of {', '.join(CLASSES)}")
            trial.append({**c, "at": datetime.datetime.now().isoformat(timespec="seconds")})
        state = self._state(trial)                      # validates pair ops against labels
        for a, b in state["forced_pairs"]:
            la, lb = state["labels"].get(a), state["labels"].get(b)
            if la != lb:
                raise ValueError(f"chromosomes {a} and {b} have different classes ({la}, {lb}); relabel first")
        self.corrections = trial
        self._recompute()
        return self.result

    def _state(self, corrections):
        labels = {c["id"]: c["classification"]["label"] for c in self.base}
        deleted, verified, forced_pairs, forced_unpaired, edited = set(), set(), [], set(), {}
        for c in corrections:
            op = c["op"]
            if op == "relabel":
                labels[c["id"]] = c["value"]
                edited.setdefault(c["id"], set()).add("classification")
                forced_pairs = [p for p in forced_pairs if c["id"] not in p]
            elif op == "pair":
                a, b = c["ids"]
                forced_pairs = [p for p in forced_pairs if a not in p and b not in p] + [(a, b)]
                forced_unpaired -= {a, b}
                edited.setdefault(a, set()).add("pair"); edited.setdefault(b, set()).add("pair")
            elif op == "unpair":
                forced_pairs = [p for p in forced_pairs if c["id"] not in p]
                forced_unpaired.add(c["id"])
                edited.setdefault(c["id"], set()).add("pair")
            elif op == "delete":
                deleted.add(c["id"]); edited.setdefault(c["id"], set()).add("deleted")
            elif op == "restore":
                deleted.discard(c["id"])
            elif op == "verify":
                verified.add(c["id"])
            elif op == "unverify":
                verified.discard(c["id"])
        return {"labels": labels, "deleted": deleted, "verified": verified, "forced_pairs": forced_pairs,
                "forced_unpaired": forced_unpaired, "edited": edited}

    # ------------------------------------------------------------------ recompute pairing onward
    def _recompute(self):
        st = self._state(self.corrections)
        chroms = []
        for b in self.base:
            c = copy.copy(b)
            c["classification"] = dict(b["classification"])
            c["morphology"] = dict(b["morphology"])
            c["provenance"] = dict(b["provenance"])
            lab = st["labels"][c["id"]]
            if lab != b["classification"]["label"]:
                c["classification"].update(label=lab, source="manual")
            c["deleted"] = c["id"] in st["deleted"]
            c["provenance"]["human_verified"] = c["id"] in st["verified"]
            c["provenance"]["edited_fields"] = sorted(st["edited"].get(c["id"], ()))
            chroms.append(c)
        active = [c for c in chroms if not c["deleted"]]
        # relative length: % of haploid autosomal length (needs a near-complete cell)
        auto = [c["morphology"]["length_px"] for c in active if c["classification"]["label"] in schema.AUTOSOMES]
        hap = sum(auto) / 2 if len(auto) >= 30 else None
        for c in chroms:
            c["morphology"]["relative_length"] = None if not hap else round(100 * c["morphology"]["length_px"] / hap, 2)
        pairs, suggestions = engine.pair_cell(chroms, st["forced_pairs"], st["forced_unpaired"])
        demo = "demo" in (self.stages["detection"]["mode"], self.stages["classification"]["mode"])
        n_clusters = sum(1 for c in self.comps if c.get("cluster"))
        ab = checks.analyse(chroms, pairs, suggestions, demo=demo, n_clusters=n_clusters,
                            subthreshold=self.det_info.get("subthreshold", []))
        # p arm up / q arm down: centromere where estimated, otherwise class template + homologue partner
        orient = orientation.decide([c for c in active if c["morphology"].get("straightened")], pairs)
        crops, align_t = {}, {}
        for c in active:
            strip = self.crops_k[c["id"] - 1]
            o = orient.get(c["id"])
            if o is not None:
                c["morphology"]["orientation"] = o
                if o["flip"]:
                    strip = strip.rotate(180)
                ref = centreline.REFERENCE.get(c["classification"]["label"])
                align_t[c["id"]] = o["t_display"] if o["t_display"] is not None else (ref[1] if ref else None)
            else:                                        # not straightened: production crop, direction unknown
                c["morphology"]["orientation"] = {"flip": False, "source": "none", "confidence": 0.0,
                                                  "t_display": None}
            crops[c["id"]] = strip
        for c in chroms:
            c["flags"] = self._chrom_flags(c)
        kimg, placements, kcells = placement.render(active, pairs, crops, align_t=align_t)
        for c in chroms:
            cell = next((k for k in kcells if c["id"] in k["members"]), None)
            c["karyogram"] = {"cell": cell["class"] if cell else None,
                              "slot": cell["members"].index(c["id"]) if cell else None,
                              "placement": placements.get(c["id"])}
        counts = {k: v for k, v in ab["class_counts"].items() if v}
        flags = []
        n = len(active)
        if n != 46:
            flags.append(f"{n} chromosomes in the analysis (a normal human cell has 46): possible numerical "
                         "abnormality, overlapping/touching chromosomes, debris, or a detection error.")
        if n_clusters:
            flags.append(f"{n_clusters} object(s) look like touching/overlapping chromosomes.")
        if demo:
            flags.append("Demo mode: trained weights not found; class labels are heuristic and unreliable.")
        if self.stages["segmentation"]["mode"] == "heuristic":
            flags.append("Masks are box-constrained thresholds (fallback), not instance segmentation; touching "
                         "neighbours inside a box are not separated.")
        nlow = sum(1 for c in active if (c["classification"]["confidence"] or 0) < 0.7
                   and c["classification"]["source"] == "model")
        if nlow:
            flags.append(f"{nlow} chromosome(s) with class confidence below 0.70: check their labels.")
        if suggestions:
            flags.append(f"{len(suggestions)} relabel suggestion(s) could explain count deviations; review before "
                         "accepting numerical findings.")
        amb = [p["pair_id"] for p in pairs if p["status"] == "ambiguous"]
        if amb:
            flags.append(f"Ambiguous pairs: {', '.join(amb)}.")
        cen = [c["morphology"]["centromere"]["status"] for c in active]
        confs = [c["classification"]["confidence"] for c in active if c["classification"]["confidence"] is not None]
        qc = {"n_detected": len(self.base), "n_active": n, "n_deleted": len(self.base) - n,
              "n_masks_ok": sum(1 for c in active if c["mask"]["status"] == "ok"),
              "n_masks_low_quality": sum(1 for c in active if c["mask"]["status"] == "low_quality"),
              "n_masks_rejected": sum(1 for c in active if c["mask"]["status"] == "rejected"),
              "n_centromere_estimated": cen.count("estimated"), "n_centromere_uncertain": cen.count("uncertain"),
              "n_centromere_unmeasurable": cen.count("unmeasurable"),
              "mean_class_conf": round(float(np.mean(confs)), 4) if confs else None,
              "n_low_class_conf": nlow, "n_pairs": len(pairs), "n_ambiguous_pairs": len(amb),
              "n_unpaired": sum(1 for c in active if c["pair"]["role"] == "unpaired"),
              "n_extra": sum(1 for c in active if c["pair"]["role"] == "extra"),
              "n_manual_corrections": len(self.corrections),
              "n_subthreshold_detections": len(self.det_info.get("subthreshold", []))}
        self._images = {"detected": self._draw_boxes(chroms), "masks": self._draw_masks(chroms),
                        "classified": self._draw_classified(chroms), "karyogram": kimg}
        res = {"schema_version": schema.SCHEMA_VERSION, "filename": self.filename,
               "image": {"width": self.gray.width, "height": self.gray.height, "sha256": self.raw_sha},
               "stages": self.stages, "chromosomes": chroms, "pairs": pairs, "class_counts": counts,
               "karyogram": {"order": CLASSES, "cells": kcells}, "abnormality": ab, "qc": qc, "flags": flags,
               "review_suggestions": suggestions,
               "detection_evidence": {"thresholds": self.det_info.get("thresholds"),
                                      "subthreshold_boxes": self.det_info.get("subthreshold", []),
                                      "note": "boxes scored below the detection threshold; not counted, shown as "
                                              "possible missed chromosomes"},
               "limitations": LIMITATIONS + [SEG_NOTE[self.seg_info["source"]]],
               "corrections": [dict(c) for c in self.corrections],
               "generated": datetime.datetime.now().isoformat(timespec="seconds")}
        res = _strip(res)
        res["images"] = {k: portal.to_data_url(v) for k, v in self._images.items()}
        errs = schema.validate(res)
        if errs:                                         # contract violation = bug; never ship silently
            log.error("result violates the schema contract (%d problems); run schema.validate() on the result", len(errs))
            raise PipelineError("Internal consistency check failed while assembling the result.", 500)
        self.result = res

    def _chrom_flags(self, c):
        f = []
        cl, mo = c["classification"], c["morphology"]
        cen = mo["centromere"]
        if cl["source"] == "model" and (cl["confidence"] or 0) < 0.7:
            f.append(f"low class confidence ({cl['confidence']:.2f})")
        if c["mask"]["status"] != "ok":
            f.append(f"mask {c['mask']['status'].replace('_', ' ')}" + (
                f": {'; '.join(c['mask']['reject_reasons'])}" if c["mask"].get("reject_reasons") else ""))
        if cen["status"] != "estimated":
            f.append(f"centromere {cen['status']}")
        ori = mo.get("orientation")
        if ori and cen["status"] != "estimated" and (ori["source"] == "none" or ori["confidence"] < orientation.LOW_CONF):
            f.append("p/q orientation is a low-confidence guess")
        ref = centreline.REFERENCE.get(cl["label"])
        if ref and cen["status"] == "estimated" and abs(cen["centromeric_index"] - ref[1]) > 0.12:
            f.append(f"centromeric index {cen['centromeric_index']:.2f} differs from reference ~{ref[1]:.2f} for "
                     f"class {cl['label']}")
        if ref and mo.get("relative_length") and abs(mo["relative_length"] - ref[0]) / ref[0] > 0.35:
            f.append(f"relative length {mo['relative_length']:.1f} % differs from reference ~{ref[0]:.1f} % for "
                     f"class {cl['label']}")
        if c["pair"]["role"] == "extra":
            f.append("extra copy of its class")
        if c.get("deleted"):
            f.append("excluded by reviewer")
        return f

    # ------------------------------------------------------------------ drawing
    def _draw_boxes(self, chroms):
        img = self.gray.convert("RGB")
        d = ImageDraw.Draw(img)
        f = placement._font(max(11, self.gray.width // 60), True)
        for c in chroms:
            col = "#94a3b8" if c.get("deleted") else PALETTE[(c["id"] - 1) % len(PALETTE)]
            d.rectangle(c["box"], outline=col, width=2)
            d.text((c["box"][0] + 1, max(0, c["box"][1] - f.size - 1)), str(c["id"]), fill=col, font=f)
        return img

    def _draw_masks(self, chroms):
        base = np.asarray(self.gray.convert("RGB"), np.float32)
        over = base.copy()
        for c in chroms:
            if c.get("deleted"):
                continue
            m = self.masks[c["id"] - 1]
            col = np.array(_rgb(PALETTE[(c["id"] - 1) % len(PALETTE)]), np.float32)
            if c["mask"]["status"] != "ok":
                col = np.array(_rgb("#d97706"), np.float32)
            over[m] = 0.45 * base[m] + 0.55 * col
        img = Image.fromarray(np.clip(over, 0, 255).astype(np.uint8))
        d = ImageDraw.Draw(img)
        for c in chroms:
            if c.get("deleted"):
                continue
            cl = c["morphology"]["centreline"]
            if len(cl) >= 2:
                d.line([tuple(p) for p in cl], fill="#f8fafc", width=1)
            cen = c["morphology"]["centromere"]
            if cen.get("position"):
                x, y = cen["position"]
                r = 3
                col = "#dc2626" if cen["status"] == "estimated" else "#f59e0b"
                d.ellipse([x - r, y - r, x + r, y + r], outline=col, width=2,
                          fill=col if cen["status"] == "estimated" else None)
        return img

    def _draw_classified(self, chroms):
        img = self.gray.convert("RGB")
        d = ImageDraw.Draw(img)
        f = placement._font(max(12, self.gray.width // 50), True)
        for c in chroms:
            if c.get("deleted"):
                continue
            lab = c["classification"]["label"]
            col = PALETTE[CLASSES.index(lab) % len(PALETTE)] if lab in CLASSES else "#475569"
            if c["classification"]["source"] == "model" and (c["classification"]["confidence"] or 0) < 0.7:
                col = "#d97706"
            x1, y1, x2, y2 = c["box"]
            d.rectangle(c["box"], outline=col, width=2)
            tw = d.textlength(lab, font=f)
            ty = y1 - f.size - 4 if y1 - f.size - 4 >= 0 else y1
            d.rectangle([x1, ty, x1 + tw + 8, ty + f.size + 4], fill=col)
            d.text((x1 + 4, ty), lab, fill="white", font=f)
        return img

    # ------------------------------------------------------------------ exports
    def export(self):
        return {k: v for k, v in self.result.items() if k != "images"}

    def pdf(self):
        return pdf_report.build(self.result, self._images)

    def docx(self):
        return docx_report.build(self.result, self._images)

    def draft_docx(self):
        return draft_report.build(self.result, self._images)

    def karyogram_png(self):
        b = io.BytesIO()
        self._images["karyogram"].save(b, "PNG")
        return b.getvalue()


def analyze(raw, filename="upload"):
    raw_sha = hashlib.sha256(raw).hexdigest() if raw else None
    gray = portal.load_image(raw)                                    # 400/413/415/422 on bad input
    comps, det_mode, det_info = detector.detect(gray)
    if not comps:
        raise NoChromosomes("No chromosomes were detected. Upload a metaphase spread image with dark chromosomes "
                            "on a light background.")
    # classification on the production crop recipe (in-distribution for the trained classifier)
    feats = [portal._features(c) for c in comps]
    crops_cls = [portal._crop(gray, c, f["angle"]) for c, f in zip(comps, feats)]
    probs, labels, emb, cls_mode = classifier.classify(crops_cls, feats)
    # instance masks -> morphology on the masks
    masks, mask_records, seg_mode, seg_source, seg_info = instances.segment(gray, comps)
    seg_info["source"] = seg_source
    a = np.asarray(gray)
    morph, crops_k = [], []
    for k, (m, rec) in enumerate(zip(masks, mask_records)):
        x1, y1, x2, y2 = rec["box"]
        pad = 6
        X1, Y1 = max(0, x1 - pad), max(0, y1 - pad)
        X2, Y2 = min(gray.width, x2 + pad), min(gray.height, y2 + pad)
        mo = centreline.analyse(m[Y1:Y2, X1:X2], a[Y1:Y2, X1:X2], (X1, Y1), rec["quality_score"],
                                refine=rec["source"] != "box-threshold")
        strip = centreline.straighten(a, mo.pop("_centreline_full", np.zeros((0, 2))), m) \
            if mo["length_px"] >= 8 else None
        # straightening is trusted only if the strip covers most of the mask (a centreline that follows a skeleton
        # branch of a bent / merged object covers little of it); otherwise use the rotated production crop
        cover = float((strip < 255).sum()) / max(int(m.sum()), 1) if strip is not None and strip.size else 0.0
        mo["straightened"] = bool(0.75 <= cover <= 1.6)
        mo["straighten_coverage"] = round(cover, 3)
        crops_k.append(Image.fromarray(strip) if mo["straightened"] else crops_cls[k])
        morph.append(mo)
    reg = registry()
    stages = {
        "detection": {"mode": det_mode, "model": reg["detection"].get("name") if det_mode == "trained" else None,
                      "weights_sha256": sha256(detector.SLOT.weights) if det_mode == "trained" else None,
                      "note": "bounding boxes"},
        "segmentation": {"mode": seg_mode, "model": seg_source,
                         "weights_sha256": sha256(resolve(reg["segmentation"]["yolo-seg"]["weights"]))
                         if seg_source == "yolo-seg" else None,
                         "note": SEG_NOTE[seg_source]},
        "classification": {"mode": cls_mode,
                           "model": reg["classification"].get("name") if cls_mode == "trained" else None,
                           "weights_sha256": sha256(classifier.SLOT.weights) if cls_mode == "trained" else None,
                           "note": "24 classes on production-recipe crops"},
        "morphology": {"mode": "heuristic", "model": None, "weights_sha256": None,
                       "note": "centreline + width constriction; centromere not validated"},
        "pairing": {"mode": "heuristic", "model": None, "weights_sha256": None,
                    "note": "class + length + centromere + band profile + embedding compatibility"},
        "karyogram": {"mode": "heuristic", "model": None, "weights_sha256": None, "note": "standard order"},
        "abnormality": {"mode": "heuristic", "model": None, "weights_sha256": None,
                        "note": "count-based numerical checks + geometry-based structural candidates"},
    }
    return Session(filename, gray, comps, masks, mask_records, morph, probs, labels, emb, crops_k, crops_cls,
                   stages, det_info, seg_info, raw_sha)
