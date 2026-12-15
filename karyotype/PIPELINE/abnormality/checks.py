"""Numerical / sex-chromosome / structural-candidate checks for ONE metaphase cell.

Every finding is a CANDIDATE for expert review (status "candidate"), never a diagnosis. Confidence is lowered when
the evidence is weak: low class confidence of the chromosomes involved, a relabel suggestion that would explain the
deviation, a total count that does not match the implied gain/loss, merged/overlapping objects, or demo models.
Structural findings come only from geometry (length / centromeric-index discordance between putative homologues)
and are always low confidence: banding-level structural analysis is not implemented/validated.
A single cell cannot establish mosaicism or a constitutional karyotype.
"""
from ..schema import AUTOSOMES, CLASSES, DISCLAIMER

HIGH_CONF = 0.90
MED_CONF = 0.70
LEN_DISCORDANCE = 1.50      # putative homologues with masks "ok" and >= MIN_LEN_PX only
CI_DISCORDANCE = 0.15       # both centromeres "estimated" with confidence >= CI_MIN_CONF
MIN_LEN_PX = 20
CI_MIN_CONF = 0.6
WEAK_DET = 0.60          # detection score below which a gain is not trusted
DUP_IOU = 0.40

SEX_PATTERNS = {
    ("XX",): "typical female pattern", ("XY",): "typical male pattern",
    ("X",): "45,X pattern (Turner syndrome pattern) candidate",
    ("XXY",): "47,XXY pattern (Klinefelter syndrome pattern) candidate",
    ("XYY",): "47,XYY pattern candidate", ("XXX",): "47,XXX pattern candidate",
    ("Y",): "single Y without X (very likely a detection/classification error)",
}


def _conf_of(c, label):
    cl = c["classification"]
    if cl.get("source") == "manual" or c.get("provenance", {}).get("human_verified"):
        return 1.0
    probs = cl.get("probs")
    if probs:
        return float(probs[CLASSES.index(label)])
    return cl.get("confidence") or 0.0


def _human_checked(c):
    return c["classification"].get("source") == "manual" or bool(c.get("provenance", {}).get("human_verified"))


def _level(score):
    return "high" if score >= 2 else "medium" if score >= 1 else "low"


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def analyse(chromosomes, pairs, suggestions=(), demo=False, n_clusters=0, subthreshold=()):
    """subthreshold: detector boxes scored below the detection threshold (evidence of possibly missed chromosomes)."""
    active = [c for c in chromosomes if not c.get("deleted")]
    counts = {}
    for c in active:
        counts[c["classification"]["label"]] = counts.get(c["classification"]["label"], 0) + 1
    n = len(active)
    nx, ny = counts.get("X", 0), counts.get("Y", 0)
    sex = "X" * nx + "Y" * ny or "none"
    sugg_classes = {}
    for s in suggestions:
        sugg_classes.setdefault(s["from"], []).append(s)
        sugg_classes.setdefault(s["to"], []).append(s)
    findings = []
    gains, losses = [], []
    autosome_delta = sum(counts.get(a, 0) - 2 for a in AUTOSOMES)

    def grade(label, members, delta):
        """0..3 points: member confidence, count consistency, no explaining suggestion, no clusters/demo."""
        ev, pts = [], 0
        confs = [_conf_of(c, label) for c in members]
        if members:
            mn = min(confs)
            ev.append(f"min class confidence of the {len(members)} chromosome(s) labelled {label}: {mn:.2f}")
            pts += 1 if mn >= HIGH_CONF else 0.5 if mn >= MED_CONF else 0
        total_delta = n - 46
        if delta != 0 and (total_delta == 0 or (total_delta > 0) != (delta > 0)):
            ev.append(f"total count {n} does not support a net {'gain' if delta > 0 else 'loss'}: another class "
                      "deviates in the opposite direction (possible misclassification)")
        else:
            pts += 1
            ev.append(f"total count {n} is consistent with the deviation")
        if label in sugg_classes:
            ev.append("a relabel suggestion could explain this deviation")
        else:
            pts += 0.5
        if n_clusters:
            ev.append(f"{n_clusters} object(s) may be overlapping/merged chromosomes")
        else:
            pts += 0.5
        cap = None
        if delta < 0 and subthreshold:
            cs = sorted(x["conf"] for x in subthreshold)
            ev.append(f"{len(cs)} sub-threshold detection(s) (score {cs[0]:.2f}-{cs[-1]:.2f}) were not counted: a "
                      "chromosome may have been missed")
            cap = 0.9
        if delta > 0:
            weak = [c["id"] for c in members if (c.get("det_conf") is not None and c["det_conf"] < WEAK_DET)
                    or any(_iou(c["box"], o["box"]) > DUP_IOU for o in active if o["id"] != c["id"])]
            if weak:
                ev.append(f"chromosome(s) {', '.join(map(str, weak))} have a low detection score or overlap another "
                          "detection (possible duplicate or false detection)")
                cap = 0.9
        if demo:
            ev.append("demo (non-trained) model in use")
            pts = 0
        if label in sugg_classes:
            cap = 0.9
        level = _level(pts if cap is None else min(pts, cap))
        # Calibration (e2e val, 734 images): with automatic labels only, "high" findings were right 18.5 % of the time
        # (15.3 % of normal cells got one), because a single missed / extra detection or one wrong label mimics a
        # monosomy / trisomy. So an automatic grade never exceeds "medium"; "high" needs every chromosome involved
        # to be human-verified or manually labelled.
        if level == "high" and not (members and all(_human_checked(c) for c in members)):
            level = "medium"
            ev.append("capped at medium: automatic detection and labels alone are not reliable enough for a "
                      "single cell (verify the chromosomes involved to raise this)")
        return level, ev

    for a in AUTOSOMES:
        k = counts.get(a, 0)
        if k == 2:
            continue
        members = [c for c in active if c["classification"]["label"] == a]
        conf, ev = grade(a, members, k - 2)
        if k == 0:
            desc, kind = f"Chromosome {a} not detected (nullisomy pattern or detection/classification miss)", "count"
        elif k == 1:
            desc, kind = f"Monosomy {a} candidate: 1 copy detected", "numerical"
        elif k == 3:
            desc, kind = f"Trisomy {a} candidate: 3 copies detected", "numerical"
        else:
            desc, kind = f"{k} copies of chromosome {a} detected", "numerical"
        findings.append({"type": kind, "class": a, "observed": k, "expected": 2, "description": desc,
                         "evidence": ev, "confidence": conf, "status": "candidate", "requires_expert_review": True})
        tag = ("" if conf != "low" else "?") + a
        if k > 2:
            gains.extend([tag] * (k - 2))
        elif k < 2:
            losses.extend([tag] * (2 - k))
    sex_desc = SEX_PATTERNS.get((sex,))
    if sex not in ("XX", "XY"):
        members = [c for c in active if c["classification"]["label"] in ("X", "Y")]
        conf, ev = grade("X" if nx else "Y", members, (nx + ny) - 2)
        findings.append({"type": "sex_chromosome", "class": None, "observed": nx + ny, "expected": "XX or XY",
                         "description": f"Sex chromosomes {sex}: " + (sex_desc or "atypical sex-chromosome count"),
                         "evidence": ev, "confidence": conf, "status": "candidate", "requires_expert_review": True})
    # structural candidates from putative homologue discordance (geometry only)
    byid = {c["id"]: c for c in active}
    for p in pairs:
        a, b = (byid.get(i) for i in p["members"])
        if not a or not b:
            continue
        la, lb = a["morphology"]["length_px"], b["morphology"]["length_px"]
        ev = []
        masks_ok = all((c.get("mask") or {}).get("status", "ok") == "ok" for c in (a, b))
        if masks_ok and min(la, lb) >= MIN_LEN_PX and max(la, lb) / min(la, lb) >= LEN_DISCORDANCE:
            ev.append(f"length ratio {max(la, lb) / min(la, lb):.2f} between chromosomes {a['id']} and {b['id']}")
        ca, cb = a["morphology"]["centromere"], b["morphology"]["centromere"]
        if ca["status"] == cb["status"] == "estimated" and \
                min(ca.get("confidence", 1.0), cb.get("confidence", 1.0)) >= CI_MIN_CONF and \
                abs(ca["centromeric_index"] - cb["centromeric_index"]) >= CI_DISCORDANCE:
            ev.append(f"centromeric index {ca['centromeric_index']:.2f} vs {cb['centromeric_index']:.2f}")
        if ev:
            findings.append({"type": "structural_candidate", "class": p["class"], "observed": None, "expected": None,
                             "description": f"Possible structural difference between putative homologues of "
                                            f"chromosome {p['class']} (pair {p['pair_id']})",
                             "evidence": ev + ["geometry only; differential condensation, bending or overlap can "
                                               "cause this; banding-level comparison not validated"],
                             "confidence": "low", "status": "candidate", "requires_expert_review": True})
    # ISCN-like candidate string
    sex_str = sex if sex != "none" else "??"
    parts = [str(n), sex_str]
    # ISCN lists numerical changes in chromosome order regardless of gain/loss
    changes = [("+", g) for g in gains] + [("-", l) for l in losses]
    parts += [f"{sign}{tag}" for sign, tag in sorted(changes, key=lambda t: (_iscn_key(t[1]), t[0]))]
    summary = ",".join(parts)
    numerical = [f for f in findings if f["type"] != "structural_candidate"]
    return {"total_count": n, "expected_total": 46, "sex_chromosomes": sex,
            "karyotype_candidate": summary, "findings": findings, "requires_expert_review": True,
            "class_counts": counts, "autosome_delta": autosome_delta,
            "summary": ("No numerical deviation detected in this cell." if not numerical else
                        f"{len(numerical)} numerical / sex-chromosome candidate finding(s); expert review required."),
            "notes": ["Candidate notation only (ISCN-like); '?' marks low-confidence identification.",
                      "One cell cannot establish a constitutional karyotype or mosaicism; analyse multiple cells.",
                      "Structural findings are geometry-based candidates; G-band level structural analysis is not "
                      "validated in this system."],
            "disclaimer": DISCLAIMER}


def _iscn_key(tag):
    t = tag.lstrip("?")
    return CLASSES.index(t) if t in CLASSES else 99
