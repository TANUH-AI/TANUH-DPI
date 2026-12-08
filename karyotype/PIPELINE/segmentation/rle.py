"""Run-length encoding for binary instance masks (numpy only, so it runs locally and on the cluster env).

Format (shared by the website pipeline and the pseudo-label generator):
    {"size": [H, W], "counts": [n0, n1, n2, ...]}
The mask is flattened in row-major (C) order. counts alternate background/foreground runs and always start with a
background run (which may be 0). sum(counts) == H * W.
"""
import numpy as np


def encode(mask):
    m = np.asarray(mask, bool)
    h, w = m.shape
    flat = m.ravel()
    if flat.size == 0:
        return {"size": [int(h), int(w)], "counts": []}
    change = np.flatnonzero(flat[1:] != flat[:-1]) + 1
    bounds = np.concatenate([[0], change, [flat.size]])
    runs = np.diff(bounds).tolist()
    if flat[0]:
        runs = [0] + runs
    return {"size": [int(h), int(w)], "counts": [int(r) for r in runs]}


def decode(rle):
    h, w = rle["size"]
    counts = np.asarray(rle["counts"], np.int64)
    if counts.sum() != h * w:
        raise ValueError(f"RLE counts sum {int(counts.sum())} != {h}x{w}")
    vals = np.zeros(len(counts), bool)
    vals[1::2] = True
    return np.repeat(vals, counts).reshape(h, w)


def area(rle):
    return int(sum(rle["counts"][1::2]))


def encode_in_box(mask_full, box):
    """Encode only the box region of a full-image mask (smaller JSON). Returns {"box": [...], "rle": {...}}."""
    x1, y1, x2, y2 = [int(v) for v in box]
    return {"box": [x1, y1, x2, y2], "rle": encode(np.asarray(mask_full, bool)[y1:y2, x1:x2])}


def decode_in_box(obj, shape):
    """Inverse of encode_in_box: full-image boolean mask of `shape` (H, W)."""
    out = np.zeros(shape, bool)
    x1, y1, x2, y2 = obj["box"]
    out[y1:y2, x1:x2] = decode(obj["rle"])
    return out
