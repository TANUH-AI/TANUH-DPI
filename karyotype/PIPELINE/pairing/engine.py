"""Putative homologue pairing within ONE metaphase cell.

Same predicted class alone does not establish homology, so every candidate pair gets a compatibility score from
independent cues, and pairs are never forced:
  length      : relative length similarity            exp(-(|ln(l1/l2)| / 0.2)^2)
  centromere  : centromeric-index similarity          exp(-(|ci1-ci2| / 0.08)^2), only if both have a CI estimate
  band        : banding-profile correlation along the centreline (max over the two orientations), mapped to 0..1
  embedding   : cosine similarity of the classifier's penultimate features (when the model exposes them), 0..1
  class_conf  : sqrt(p1 * p2) of the shared predicted class
score = weighted mean over the cues that are available (weights renormalised).

Per class with n members:  n=1 -> unpaired;  n=2 -> pair;  n>=3 -> maximum-weight matching, leftover = "extra".
A pair is "ambiguous" if its score < PAIR_OK, a member's class confidence < CONF_OK, or (n>=3) the best and the
second-best matching differ by < AMBIG_MARGIN. Manual decisions (forced pairs / forced unpaired ids) take priority.
Also produces relabel SUGGESTIONS (never applied automatically) when a surplus class and a deficit class can be
reconciled by a chromosome's second-choice label.
"""
import itertools
import math

import numpy as np

from ..schema import CLASSES, AUTOSOMES

WEIGHTS = {"length": 0.30, "centromere": 0.15, "band": 0.20, "embedding": 0.15, "class_conf": 0.20}
PAIR_OK = 0.55
CONF_OK = 0.80
AMBIG_MARGIN = 0.08
SUGGEST_MIN_P = 0.05


def _band_sim(a, b):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    if len(a) < 4 or len(b) < 4 or a.std() < 1e-6 or b.std() < 1e-6:
        return None
    a = (a - a.mean()) / a.std()
    best = -1.0
    for bb in (b, b[::-1]):
        bz = (bb - bb.mean()) / bb.std()
        best = max(best, float(np.mean(a * bz)))
    return (best + 1) / 2


def compatibility(c1, c2, label):
    """Score two chromosomes as putative homologues of `label`. Returns (score, components, reasons)."""
    comp, reasons = {}, []
    l1, l2 = c1["morphology"]["length_px"], c2["morphology"]["length_px"]
    if l1 > 0 and l2 > 0:
        r = max(l1, l2) / min(l1, l2)
        comp["length"] = math.exp(-(math.log(r) / 0.2) ** 2)
        reasons.append(f"length ratio {r:.2f}")
    ce1, ce2 = c1["morphology"]["centromere"], c2["morphology"]["centromere"]
    if ce1.get("centromeric_index") is not None and ce2.get("centromeric_index") is not None \
            and ce1["status"] != "unmeasurable" and ce2["status"] != "unmeasurable":
        d = abs(ce1["centromeric_index"] - ce2["centromeric_index"])
        comp["centromere"] = math.exp(-(d / 0.08) ** 2)
        reasons.append(f"centromeric index {ce1['centromeric_index']:.2f} vs {ce2['centromeric_index']:.2f}"
                       + ("" if ce1["status"] == ce2["status"] == "estimated" else " (uncertain estimate)"))
    else:
        reasons.append("centromeric index not available for both")
    bs = _band_sim(c1["morphology"].get("band_profile", []), c2["morphology"].get("band_profile", []))
    if bs is not None:
        comp["band"] = bs
        reasons.append(f"band-profile similarity {bs:.2f}")
    e1, e2 = c1.get("_embedding"), c2.get("_embedding")
    if e1 is not None and e2 is not None:
        n1, n2 = float(np.linalg.norm(e1)), float(np.linalg.norm(e2))
        if n1 > 0 and n2 > 0:
            cos = float(np.dot(e1, e2) / (n1 * n2))
            comp["embedding"] = max(0.0, cos)
            reasons.append(f"appearance-embedding similarity {cos:.2f}")
    p1, p2 = _p(c1, label), _p(c2, label)
    if p1 is not None and p2 is not None:
        comp["class_conf"] = math.sqrt(max(p1, 0) * max(p2, 0))
        reasons.append(f"both classified {label} ({p1:.2f}, {p2:.2f})")
    else:
        reasons.append(f"both labelled {label} (no model confidence)")
    wsum = sum(WEIGHTS[k] for k in comp)
    score = sum(WEIGHTS[k] * v for k, v in comp.items()) / wsum if wsum else 0.0
    return round(score, 3), {k: round(v, 3) for k, v in comp.items()}, reasons


def _p(c, label):
    cl = c["classification"]
    if cl.get("source") == "manual":
        return 1.0
    probs = cl.get("probs")
    if probs:
        return float(probs[CLASSES.index(label)])
    return cl.get("confidence")


def _matchings(ids):
    """All maximal matchings of a small id list (each leaves at most n % 2 + extras unmatched).
    For n <= 8 exact enumeration of perfect/near-perfect matchings; returns list of list-of-pairs."""
    ids = list(ids)
    if len(ids) < 2:
        return [[]]
    first, rest = ids[0], ids[1:]
    out = []
    for i, other in enumerate(rest):
        remaining = rest[:i] + rest[i + 1:]
        for m in _matchings(remaining):
            out.append([(first, other)] + m)
    if len(ids) % 2 == 1:                       # first stays unmatched
        out.extend(_matchings(rest))
    return out


def _best_matching(ids, score):
    """Maximum total score with the maximum number of pairs (floor(n/2)). Returns (best, second_best_total)."""
    n_pairs = len(ids) // 2
    if len(ids) <= 8:
        cands = [m for m in _matchings(ids) if len(m) == n_pairs]
    else:                                        # greedy for unusually large groups
        pairs = sorted(itertools.combinations(ids, 2), key=lambda p: -score[p])
        used, m = set(), []
        for a, b in pairs:
            if a not in used and b not in used:
                m.append((a, b)); used |= {a, b}
        cands = [m[:n_pairs]]
    totals = sorted(((sum(score[p] for p in m), m) for m in cands), key=lambda t: -t[0])
    best = totals[0][1] if totals else []
    second = totals[1][0] if len(totals) > 1 else None
    return best, (totals[0][0] if totals else 0.0), second


def pair_cell(chromosomes, forced_pairs=(), forced_unpaired=()):
    """chromosomes: schema CHROMOSOME dicts (deleted ones ignored). Mutates each chromosome's "pair" field and
    returns (pairs, suggestions)."""
    active = [c for c in chromosomes if not c.get("deleted")]
    byid = {c["id"]: c for c in active}
    for c in chromosomes:
        c["pair"] = {"pair_id": None, "partner_id": None, "role": "unpaired", "status": "unpaired"}
    forced_unpaired = set(forced_unpaired)
    groups = {}
    for c in active:
        groups.setdefault(c["classification"]["label"], []).append(c["id"])
    pairs = []
    for label in CLASSES + sorted(set(groups) - set(CLASSES)):
        ids = sorted(groups.get(label, []))
        if not ids:
            continue
        manual = [tuple(p) for p in forced_pairs if p[0] in ids and p[1] in ids]
        taken = {i for p in manual for i in p}
        free = [i for i in ids if i not in taken and i not in forced_unpaired]
        score, comps, reasons = {}, {}, {}
        for a, b in itertools.combinations(free, 2):
            s, cp, rs = compatibility(byid[a], byid[b], label)
            score[(a, b)] = score[(b, a)] = s
            comps[(a, b)] = comps[(b, a)] = cp
            reasons[(a, b)] = reasons[(b, a)] = rs
        best, best_total, second_total = _best_matching(free, score) if len(free) >= 2 else ([], 0.0, None)
        k = 0
        for a, b in manual:
            k += 1
            s, cp, rs = compatibility(byid[a], byid[b], label)
            pairs.append(_mk_pair(label, k, a, b, s, cp, ["manual pairing"] + rs, "confident"))
        for a, b in best:
            k += 1
            s = score[(a, b)]
            status, why = "confident", []
            if s < PAIR_OK:
                status = "ambiguous"; why.append(f"low compatibility score {s:.2f} (< {PAIR_OK})")
            low = [i for i in (a, b) if (_p(byid[i], label) or 0) < CONF_OK]
            if low:
                status = "ambiguous"; why.append("low class confidence for chromosome(s) " + ", ".join(map(str, low)))
            if len(free) >= 3 and second_total is not None and best_total - second_total < AMBIG_MARGIN:
                status = "ambiguous"
                why.append(f"alternative pairing nearly as good (margin {best_total - second_total:.2f})")
            pairs.append(_mk_pair(label, k, a, b, s, comps[(a, b)], why + reasons[(a, b)], status))
        paired = {i for p in pairs if p["class"] == label for i in p["members"]}
        n_max = 2 if label in AUTOSOMES or label == "X" else 1 if label == "Y" else 0
        leftovers = [i for i in ids if i not in paired]
        for i in leftovers:
            c = byid[i]
            surplus = len(ids) > n_max
            c["pair"] = {"pair_id": None, "partner_id": None, "role": "extra" if surplus else "unpaired",
                         "status": "extra" if surplus else "unpaired"}
    for p in pairs:
        a, b = p["members"]
        for x, y in ((a, b), (b, a)):
            byid[x]["pair"] = {"pair_id": p["pair_id"], "partner_id": y, "role": "paired", "status": p["status"]}
    return pairs, suggest_relabels(active)


def _mk_pair(label, k, a, b, s, comp, reasons, status):
    return {"pair_id": f"{label}-{chr(96 + k) if k <= 26 else k}", "class": label, "members": [a, b],
            "score": round(float(s), 3), "status": status, "components": comp, "reasons": reasons}


def suggest_relabels(active):
    """Surplus class (count above expected) + deficit class (below expected): if a surplus-class chromosome has the
    deficit class as a plausible alternative, suggest it. Never applied automatically."""
    counts = {}
    for c in active:
        counts[c["classification"]["label"]] = counts.get(c["classification"]["label"], 0) + 1
    nx, ny = counts.get("X", 0), counts.get("Y", 0)

    def expected(lab):
        if lab in AUTOSOMES:
            return 2
        return None

    deficit = {lab for lab in AUTOSOMES if counts.get(lab, 0) < 2}
    surplus = {lab for lab in AUTOSOMES if counts.get(lab, 0) > 2}
    if nx + ny > 2:
        surplus |= {"X"} if nx > 2 or (nx == 2 and ny >= 1) else set()
        surplus |= {"Y"} if ny > 1 else set()
    if nx + ny < 2:
        deficit |= {"X", "Y"}
    out = []
    for c in active:
        cl = c["classification"]
        lab, probs = cl["label"], cl.get("probs")
        if lab not in surplus or not probs or cl.get("source") == "manual":
            continue
        order = np.argsort(probs)[::-1]
        for j in order[1:4]:
            alt = CLASSES[int(j)]
            if alt in deficit and probs[j] >= SUGGEST_MIN_P:
                out.append({"type": "relabel", "id": c["id"], "from": lab, "to": alt,
                            "p_from": round(float(probs[CLASSES.index(lab)]), 3), "p_to": round(float(probs[j]), 3),
                            "reason": f"class {lab} has {counts.get(lab, 0)} copies and class {alt} has "
                                      f"{counts.get(alt, 0)}; chromosome {c['id']} has {alt} as an alternative "
                                      f"(p={probs[j]:.2f}). Review before accepting any numerical finding."})
                break
    return out
