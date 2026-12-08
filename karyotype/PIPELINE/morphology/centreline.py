"""Chromosome centreline, length, width/band profiles and centromere ESTIMATE from an instance mask (numpy + OpenCV).

Method (image geometry only, no trained landmark model, because no expert centromere annotations exist):
  1. clean the mask (largest component, holes filled, light open/close)
  2. Zhang-Suen skeleton -> longest geodesic path (removes spurs) -> extended to the mask tips along the end tangents
  3. smoothed, resampled at 1 px -> centreline; length = arc length
  4. width profile = chord length perpendicular to the centreline; band profile = mean darkness along each chord
  5. centromere candidate = most prominent constriction (local width minimum) in 8-92 % of the length
  6. confidence from constriction prominence, ambiguity versus the 2nd candidate, skeleton branching, size and mask
     quality. Below thresholds the centromere is reported as "uncertain" or "unmeasurable", never forced.
The p arm is defined as the shorter arm: the centreline is oriented p-ter -> q-ter when a centromere is estimated.
Nothing here is validated against expert ground truth; see EVALUATION/morphology for the plausibility check.
"""
import math
from collections import deque

import cv2
import numpy as np

METHOD = "skeleton-centreline + width-constriction (image geometry; unvalidated)"
METHOD_V2 = ("skeleton-centreline + width/stain constriction, class-plausibility prior, 2x sampling of small "
             "chromosomes (image geometry; unvalidated)")
# Switchable parts of the estimator (EVALUATION/morphology/centromere_eval.py compares them one by one).
#   prior    class-typical centromeric index as a LOGIT term on each candidate (never creates a candidate)
#   iod      constriction measured on width x darkness (stain per unit length) together with the width
#   upsample chromosomes shorter than UPSAMPLE_BELOW px are measured on a 2x resampled mask and crop
LEGACY_OPTS = {"prior": False, "iod": False, "upsample": False}
# Default = legacy. Measured 2026-11-30 (EVALUATION/morphology/): each option raises coverage but not accuracy.
#   iod/upsample: on synthetic chromosomes with a known centromere more are measured but more of them are wrong
#                 (length 45 px: 14/56 wrong vs 7/45 legacy); on real cells the extra pairs agree at chance level.
#   prior:        pulls both homologues toward the typical index, which hides the CI discordance the structural check
#                 looks for and inflates the CI-similarity score in pairing (circular), so it must not feed those.
DEFAULT_OPTS = LEGACY_OPTS
UPSAMPLE_BELOW = 70
PRIOR_SIGMA = 0.12      # spread of the class prior on the centromeric index (px-free; covers biology + bending)
PRIOR_LOGIT = 2.0       # logit change between a perfectly plausible (+1) and an impossible (-1) position
MIN_LENGTH_PX = 18
EST_CONF = 0.5          # >= -> "estimated"
UNC_CONF = 0.25         # >= -> "uncertain" (position given, flagged); below -> "unmeasurable"

# Approximate reference values (relative length = % of haploid autosomal length; centromeric index = p/(p+q)),
# compiled from standard cytogenetic tables. Used ONLY as plausibility priors and for flags, never as ground truth.
REFERENCE = {
    "1": (8.44, 0.48), "2": (8.02, 0.39), "3": (6.83, 0.47), "4": (6.30, 0.29), "5": (6.08, 0.29),
    "6": (5.90, 0.39), "7": (5.36, 0.39), "8": (4.93, 0.34), "9": (4.80, 0.35), "10": (4.59, 0.33),
    "11": (4.61, 0.40), "12": (4.66, 0.27), "13": (3.74, 0.17), "14": (3.56, 0.19), "15": (3.46, 0.20),
    "16": (3.36, 0.41), "17": (3.25, 0.34), "18": (2.93, 0.31), "19": (2.67, 0.47), "20": (2.56, 0.45),
    "21": (1.90, 0.25), "22": (2.04, 0.27), "X": (5.12, 0.40), "Y": (2.15, 0.28),
}


def morph_class(ci):
    """Human-cytogenetics convention (Levan-style CI cut-offs; subtelocentric merged into acrocentric)."""
    if ci is None:
        return "uncertain"
    if ci >= 0.375:
        return "metacentric"
    if ci >= 0.25:
        return "submetacentric"
    return "acrocentric"


# ------------------------------------------------------------------ mask cleanup + skeleton
def clean_mask(mask):
    m = np.asarray(mask, np.uint8)
    if m.sum() == 0:
        return m.astype(bool)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n > 2:
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        m = (lab == keep).astype(np.uint8)
    # fill holes: flood the background from the border
    h, w = m.shape
    pad = np.zeros((h + 2, w + 2), np.uint8)
    pad[1:-1, 1:-1] = m
    flood = pad.copy()
    cv2.floodFill(flood, np.zeros((h + 4, w + 4), np.uint8), (0, 0), 1)
    holes = (flood == 0)[1:-1, 1:-1]
    m = (m.astype(bool) | holes).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    sm = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_CLOSE, k), cv2.MORPH_OPEN, k)
    return (sm if sm.sum() >= 0.8 * m.sum() else m).astype(bool)


def refine_boundary(mask, gray):
    """Instance masks from promptable models (SAM2) are smooth and hide the primary constriction. Keep the instance
    region (it separates neighbours) but take the boundary from intensity: Otsu threshold over the slightly dilated
    instance region, intersected with that region. Falls back to the input mask if the result is implausible."""
    m = np.asarray(mask, bool)
    if m.sum() < 20:
        return m
    reg = cv2.dilate(m.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))).astype(bool)
    vals = np.asarray(gray)[reg].astype(np.uint8)
    if vals.size < 30 or vals.std() < 3:
        return m
    t, _ = cv2.threshold(vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    dark = (np.asarray(gray) < t) & reg
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark.astype(np.uint8), connectivity=8)
    if n < 2 or stats[1:, cv2.CC_STAT_AREA].max() < 0.85 * dark.sum():
        return m                                    # refinement fragments the chromosome: keep the instance mask
    r = clean_mask(dark)
    if not (0.5 * m.sum() <= r.sum() <= 1.3 * m.sum()) or _extent(r) < 0.85 * _extent(m):
        return m
    return r


def _extent(mask):
    """Length of the major-axis projection (px)."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 3:
        return 0.0
    p = np.stack([xs, ys], 1).astype(float)
    p -= p.mean(0)
    _, v = np.linalg.eigh(np.cov(p.T))
    t = p @ v[:, 1]
    return float(t.max() - t.min())


def zhang_suen(mask):
    """Zhang-Suen thinning, vectorised numpy. Returns a 1-px wide boolean skeleton."""
    img = np.pad(np.asarray(mask, np.uint8), 1)
    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            P = img
            p2, p3, p4 = P[:-2, 1:-1], P[:-2, 2:], P[1:-1, 2:]
            p5, p6, p7 = P[2:, 2:], P[2:, 1:-1], P[2:, :-2]
            p8, p9 = P[1:-1, :-2], P[:-2, :-2]
            c = P[1:-1, 1:-1]
            nb = [p2, p3, p4, p5, p6, p7, p8, p9]
            B = sum(x.astype(np.int16) for x in nb)
            seq = nb + [p2]
            A = sum(((seq[i] == 0) & (seq[i + 1] == 1)).astype(np.int16) for i in range(8))
            if step == 0:
                c1 = (p2 * p4 * p6) == 0
                c2 = (p4 * p6 * p8) == 0
            else:
                c1 = (p2 * p4 * p8) == 0
                c2 = (p2 * p6 * p8) == 0
            rm = (c == 1) & (B >= 2) & (B <= 6) & (A == 1) & c1 & c2
            if rm.any():
                img[1:-1, 1:-1][rm] = 0
                changed = True
    return img[1:-1, 1:-1].astype(bool)


def _longest_path(skel):
    """Longest geodesic path through an 8-connected skeleton (two BFS passes). Returns (path Nx2 [x,y], n_branch)."""
    ys, xs = np.nonzero(skel)
    if len(xs) == 0:
        return np.zeros((0, 2)), 0
    idx = {(int(x), int(y)): i for i, (x, y) in enumerate(zip(xs, ys))}
    nbrs = [[] for _ in range(len(xs))]
    for i, (x, y) in enumerate(zip(xs, ys)):
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx or dy:
                    j = idx.get((int(x) + dx, int(y) + dy))
                    if j is not None:
                        nbrs[i].append(j)
    deg = np.array([len(n) for n in nbrs])
    # junctions by crossing number (0->1 transitions around the 8-neighbourhood >= 3); plain 8-neighbour degree
    # over-counts staircase segments
    sk = np.pad(np.asarray(skel, np.uint8), 1)
    ring = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0)]
    n_branch = 0
    for x, y in zip(xs, ys):
        v = [sk[y + 1 + dy, x + 1 + dx] for dy, dx in ring]
        if sum(1 for i in range(8) if v[i] == 0 and v[i + 1] == 1) >= 3:
            n_branch += 1

    def bfs(src):
        dist = np.full(len(xs), -1)
        prev = np.full(len(xs), -1)
        dist[src] = 0
        q = deque([src])
        while q:
            u = q.popleft()
            for v in nbrs[u]:
                if dist[v] < 0:
                    dist[v] = dist[u] + 1
                    prev[v] = u
                    q.append(v)
        far = int(np.argmax(dist))
        return far, prev

    start = int(np.argmin(deg)) if (deg == 1).any() else 0
    a, _ = bfs(start)
    b, prev = bfs(a)
    path = [b]
    while path[-1] != a and prev[path[-1]] >= 0:
        path.append(int(prev[path[-1]]))
    pts = np.array([[xs[i], ys[i]] for i in path], float)
    return pts, n_branch


def _extend_to_tips(pts, mask, k=6):
    """Skeleton ends stop ~half a width before the tips: extend each end along its tangent until leaving the mask."""
    h, w = mask.shape

    def walk(end, back):
        d = end - back
        n = np.linalg.norm(d)
        if n < 1e-6:
            return []
        d = d / n
        out, p = [], end.copy()
        for _ in range(int(max(h, w))):
            p = p + 0.5 * d
            x, y = int(round(p[0])), int(round(p[1]))
            if not (0 <= x < w and 0 <= y < h) or not mask[y, x]:
                break
            out.append(p.copy())
        return out[1::2] if len(out) > 1 else out

    if len(pts) < 2:
        return pts
    kk = min(k, len(pts) - 1)
    head = walk(pts[0], pts[kk])[::-1]
    tail = walk(pts[-1], pts[-1 - kk])
    parts = [np.array(head).reshape(-1, 2), pts, np.array(tail).reshape(-1, 2)]
    return np.concatenate(parts, 0)


def _smooth_resample(pts, win=5, step=1.0):
    if len(pts) < 3:
        return pts
    if len(pts) > win:
        ker = np.ones(win) / win
        padded = np.concatenate([np.repeat(pts[:1], win // 2, 0), pts, np.repeat(pts[-1:], win // 2, 0)], 0)
        sm = np.stack([np.convolve(padded[:, i], ker, mode="valid") for i in range(2)], 1)
        sm[0], sm[-1] = pts[0], pts[-1]                 # keep the true tips
        pts = sm
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    if s[-1] < step:
        return pts
    t = np.arange(0, s[-1] + 1e-9, step)
    return np.stack([np.interp(t, s, pts[:, 0]), np.interp(t, s, pts[:, 1])], 1)


def _pca_line(mask):
    ys, xs = np.nonzero(mask)
    p = np.stack([xs, ys], 1).astype(float)
    c = p.mean(0)
    if len(p) < 3:
        return np.array([c, c])
    _, v = np.linalg.eigh(np.cov((p - c).T))
    u = v[:, 1]
    t = (p - c) @ u
    return np.array([c + u * t.min(), c + u * t.max()])


def _bilinear(img, x, y):
    h, w = img.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x0 + 1] * fx * (1 - fy)
            + img[y0 + 1, x0] * (1 - fx) * fy + img[y0 + 1, x0 + 1] * fx * fy)


def _normals(c):
    t = np.gradient(c, axis=0)
    n = np.linalg.norm(t, axis=1, keepdims=True)
    n[n == 0] = 1
    t = t / n
    return np.stack([-t[:, 1], t[:, 0]], 1)


def profiles(c, mask, gray, half=None):
    """Chord width and mean darkness perpendicular to centreline c (N x 2). Returns (width, darkness, half)."""
    mf = mask.astype(np.float32)
    dark = 255.0 - gray.astype(np.float32)
    nrm = _normals(c)
    if half is None:
        dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
        half = float(max(3.0, 2.5 * dt.max()))
    offs = np.arange(-half, half + 0.01, 0.5)
    X = c[:, 0:1] + nrm[:, 0:1] * offs[None, :]
    Y = c[:, 1:2] + nrm[:, 1:2] * offs[None, :]
    inside = _bilinear(mf, X, Y) >= 0.5
    # chord = contiguous inside run through the centre sample
    mid = len(offs) // 2
    width = np.zeros(len(c))
    for i in range(len(c)):
        row = inside[i]
        if not row[mid]:
            continue
        l = mid
        while l > 0 and row[l - 1]:
            l -= 1
        r = mid
        while r < len(row) - 1 and row[r + 1]:
            r += 1
        width[i] = (r - l + 1) * 0.5
    d = _bilinear(dark, X, Y)
    darkness = np.where(inside.any(1), (d * inside).sum(1) / np.maximum(inside.sum(1), 1), 0.0)
    return width, darkness, half


def _resample(v, n=64):
    if len(v) == 0:
        return [0.0] * n
    x = np.linspace(0, len(v) - 1, n)
    return np.interp(x, np.arange(len(v)), v)


def _smooth(v, n):
    k = max(3, int(round(n * 0.06)) | 1)
    return np.convolve(np.pad(v, k // 2, mode="edge"), np.ones(k) / k, mode="valid")


def _prominence(w, i, med, win):
    left, right = w[max(0, i - win):i], w[i + 1:i + 1 + win]
    if len(left) == 0 or len(right) == 0:
        return None
    return (min(left.max(), right.max()) - w[i]) / med


def prior_weight(t, ref_ci, sigma=PRIOR_SIGMA):
    """Plausibility 0..1 of a centromere at relative position t (0 = one end, orientation unknown) for a class whose
    typical centromeric index is ref_ci."""
    d = min(t, 1.0 - t)
    return float(math.exp(-0.5 * ((d - ref_ci) / sigma) ** 2))


def _centromere(width, length, darkness=None, ref_ci=None, opts=None):
    """Most prominent constriction of the smoothed width profile in 8-92 % of the length.
    opts (see DEFAULT_OPTS); with opts=None / all False this is the original width-only estimator.
    Returns (index | None, confidence 0..1, details)."""
    opts = opts or LEGACY_OPTS
    n = len(width)
    if n < MIN_LENGTH_PX:
        return None, 0.0, {"reason": "too short"}
    w = _smooth(width, n)
    med = float(np.median(w[w > 0])) if (w > 0).any() else 0.0
    if med <= 0:
        return None, 0.0, {"reason": "no width"}
    q, medq = None, 0.0
    if opts.get("iod") and darkness is not None:
        q = _smooth(width * darkness, n)                # stain per unit length: a narrow neck holds less stain
        medq = float(np.median(q[q > 0])) if (q > 0).any() else 0.0
        if medq <= 0:
            q = None
    lo, hi = int(0.08 * n), int(0.92 * n)
    win = max(3, int(0.25 * n))
    cands = []
    for i in range(max(lo, 1), min(hi, n - 1)):
        if w[i] <= w[i - 1] and w[i] <= w[i + 1]:
            pw = _prominence(w, i, med, win)
            if pw is None:
                continue
            prom = pw
            if q is not None:
                pq = _prominence(q, i, medq, win)
                prom = 0.6 * pw + 0.4 * max(pq if pq is not None else 0.0, 0.0)
            pr = prior_weight(i / max(n - 1, 1), ref_ci) if (opts.get("prior") and ref_ci) else None
            z = (prom - 0.15) / 0.05 + (PRIOR_LOGIT * (pr - 0.5) if pr is not None else 0.0)
            cands.append((z, prom, i, pr, pw))
    if not cands:
        return None, 0.0, {"reason": "no constriction", "median_width": med}
    cands.sort(reverse=True)
    z, prom, i, pr, pw = cands[0]
    second = cands[1][1] if len(cands) > 1 else 0.0
    conf = 1.0 / (1.0 + math.exp(-z))
    if second > 0:
        conf *= min(1.0, 0.5 + (prom - second) / max(prom, 1e-6))   # ambiguous second constriction
    det = {"prominence": round(float(prom), 3), "second_prominence": round(float(second), 3),
           "median_width": round(med, 2)}
    if q is not None:
        det["width_prominence"] = round(float(pw), 3)
    if pr is not None:
        det["class_prior"] = round(float(pr), 3)
    return i, float(conf), det


def _upsample(m, gray, s=2):
    h, w = m.shape
    mu = cv2.resize(m.astype(np.uint8) * 255, (w * s, h * s), interpolation=cv2.INTER_LINEAR) > 127
    gu = cv2.resize(np.asarray(gray, np.uint8), (w * s, h * s), interpolation=cv2.INTER_CUBIC)
    return mu, gu


def analyse(mask, gray, offset=(0, 0), mask_quality=1.0, refine=False, cls=None, opts=None):
    """Morphology of one chromosome. mask/gray: same-shape arrays (crop around the chromosome).
    offset: (x, y) of the crop's top-left corner in image coordinates (centreline/positions are returned in image
    coordinates). cls: predicted class label ("1".."22","X","Y") used only as a plausibility prior for the centromere
    (never to create one). opts: DEFAULT_OPTS / LEGACY_OPTS. Returns the schema's "morphology" dict
    (relative_length filled in later at cell level)."""
    opts = DEFAULT_OPTS if opts is None else opts
    method = METHOD_V2 if any(opts.values()) else METHOD
    m = refine_boundary(clean_mask(mask), gray) if refine else clean_mask(mask)
    area = int(m.sum())
    ox, oy = offset
    base = {"length_px": 0.0, "area_px": area, "width_mean_px": 0.0, "centreline": [], "relative_length": None,
            "band_profile": [0.0] * 64, "width_profile": [0.0] * 64}
    unmeasurable = {"status": "unmeasurable", "position": None, "t": None, "p_length_px": None,
                    "q_length_px": None, "centromeric_index": None, "arm_ratio": None, "morph_class": "uncertain",
                    "confidence": 0.0, "method": method, "validated": False, "details": {}}
    if area < 20:
        base["centromere"] = dict(unmeasurable, details={"reason": "mask too small"})
        return base
    g = np.asarray(gray)
    sc = 1
    if opts.get("upsample") and _extent(m) < UPSAMPLE_BELOW:
        m, g = _upsample(m, g)
        sc = 2
    skel = zhang_suen(m)
    path, n_branch = _longest_path(skel)
    if len(path) < 3:
        path, n_branch = _pca_line(m), 0
    path = _extend_to_tips(path, m)
    c = _smooth_resample(path)
    if len(c) < 2:
        c = _pca_line(m)
    width, darkness, _ = profiles(c, m, g)
    seg = np.linalg.norm(np.diff(c, axis=0), axis=1)
    length = (float(seg.sum()) + 1.0) / sc                    # px of the original image
    wmean = float(width[width > 0].mean()) / sc if (width > 0).any() else 0.0
    base.update(length_px=round(length, 1), width_mean_px=round(wmean, 2))
    ref = REFERENCE.get(str(cls)) if cls is not None else None
    idx, conf, det = _centromere(width, len(c), darkness, ref[1] if ref else None, opts)
    det["skeleton_branch_points"] = n_branch
    if sc > 1:
        det["sampling"] = f"{sc}x"
    # penalties: branching skeleton (overlap/bent/merged), poor mask, short chromosome
    if n_branch > 2:
        conf *= 0.6
        det["penalty_branching"] = True
    conf *= float(np.clip(mask_quality, 0.0, 1.0)) ** 0.5
    if length < 30:
        conf *= 0.7
        det["penalty_short"] = True
    cen = dict(unmeasurable, details=det)
    if idx is not None and conf >= UNC_CONF:
        t = idx / max(len(c) - 1, 1)
        if t > 0.5:                                  # orient p-ter -> q-ter (p = shorter arm)
            c, width, darkness = c[::-1], width[::-1], darkness[::-1]
            idx = len(c) - 1 - idx
            t = 1 - t
        p_len = float(np.linalg.norm(np.diff(c[:idx + 1], axis=0), axis=1).sum()) / sc if idx > 0 else 0.0
        q_len = max(length - p_len, 1e-6)
        ci = p_len / (p_len + q_len)
        px, py = (c[idx, 0] + 0.5) / sc - 0.5 + ox, (c[idx, 1] + 0.5) / sc - 0.5 + oy
        cen = {"status": "estimated" if conf >= EST_CONF else "uncertain",
               "position": [round(float(px), 1), round(float(py), 1)],
               "t": round(float(t), 3), "p_length_px": round(p_len, 1), "q_length_px": round(q_len, 1),
               "centromeric_index": round(float(ci), 3), "arm_ratio": round(q_len / max(p_len, 1e-6), 2),
               "morph_class": morph_class(ci), "confidence": round(float(conf), 3), "method": method,
               "validated": False, "details": det}
    else:
        cen["confidence"] = round(float(conf), 3)
    cf = (c + 0.5) / sc - 0.5 + np.array([ox, oy])           # centreline in image coordinates
    step = max(1, len(cf) // 40)
    base["centreline"] = [[round(float(x), 1), round(float(y), 1)] for x, y in cf[::step]]
    if len(cf) and (len(cf) - 1) % step:
        base["centreline"].append([round(float(cf[-1, 0]), 1), round(float(cf[-1, 1]), 1)])
    base["band_profile"] = [round(float(v), 2) for v in _resample(darkness)]
    base["width_profile"] = [round(float(v) / sc, 2) for v in _resample(width)]
    base["centromere"] = cen
    base["_centreline_full"] = cf if sc == 1 else _smooth_resample(cf)   # internal (dropped before JSON), ~1 px spacing
    return base


def straighten(gray, centreline_full, mask_full, half=None, pad=2):
    """Resample the chromosome along its centreline into an upright strip (p-ter at the top when oriented).
    gray, mask_full: full-image arrays; centreline_full: N x 2 image coordinates at ~1 px spacing.
    Returns a uint8 image (white background) or None."""
    c = np.asarray(centreline_full, float)
    if len(c) < 4:
        return None
    if half is None:
        x1, y1 = np.floor(c.min(0)).astype(int) - 40
        x2, y2 = np.ceil(c.max(0)).astype(int) + 40
        sub = mask_full[max(0, y1):y2, max(0, x1):x2].astype(np.uint8)
        dt = cv2.distanceTransform(sub, cv2.DIST_L2, 5) if sub.size else np.zeros(1)
        half = float(max(4.0, 1.6 * dt.max() + pad))
    nrm = _normals(c)
    offs = np.arange(-half, half + 0.01, 1.0)
    X = c[:, 0:1] + nrm[:, 0:1] * offs[None, :]
    Y = c[:, 1:2] + nrm[:, 1:2] * offs[None, :]
    g = _bilinear(np.asarray(gray, np.float32), X, Y)
    m = _bilinear(np.asarray(mask_full, np.float32), X, Y) >= 0.5
    out = np.where(m, g, 255.0)
    return np.clip(out, 0, 255).astype(np.uint8)
