"""Save and reload a pipeline Session, so that no VM has to keep it in memory.

A Session holds what the networks produced (grayscale image, masks, strips, per-chromosome records, embeddings) plus
the list of manual corrections. Everything after pairing is recomputed from those, without any network. It is written
as an .npz: arrays plus one JSON tree. It is deliberately NOT pickle: loading a pickle from a bucket that other
services can write to would allow code execution.
"""
import io
import json

import numpy as np
from PIL import Image

FORMAT = "karyotype-session/1"
FIELDS = ("filename", "gray", "comps", "masks", "crops_k", "stages", "det_info", "seg_info", "raw_sha",
          "corrections", "base")


def _encode(o, arrays):
    if o is None or isinstance(o, (bool, str)):
        return o
    if isinstance(o, np.generic):                       # before int / float: np.float64 subclasses float
        arrays.append(np.asarray(o))
        return {"~": "scalar", "i": len(arrays) - 1}
    if isinstance(o, (int, float)):
        return o
    if isinstance(o, list):
        return [_encode(v, arrays) for v in o]
    if isinstance(o, tuple):
        return {"~": "tuple", "v": [_encode(v, arrays) for v in o]}
    if isinstance(o, (set, frozenset)):
        return {"~": "set", "v": [_encode(v, arrays) for v in o]}
    if isinstance(o, dict):
        if all(isinstance(k, str) and k != "~" for k in o):
            return {k: _encode(v, arrays) for k, v in o.items()}
        return {"~": "map", "v": [[_encode(k, arrays), _encode(v, arrays)] for k, v in o.items()]}
    if isinstance(o, np.ndarray):
        if o.dtype.hasobject:
            raise TypeError("object arrays cannot be stored")
        arrays.append(o)
        return {"~": "array", "i": len(arrays) - 1}
    if isinstance(o, Image.Image):
        arrays.append(np.asarray(o))
        return {"~": "image", "i": len(arrays) - 1, "mode": o.mode}
    raise TypeError(f"cannot store a value of type {type(o).__name__}")


def _decode(o, arrays):
    if isinstance(o, list):
        return [_decode(v, arrays) for v in o]
    if not isinstance(o, dict):
        return o
    tag = o.get("~")
    if tag is None:
        return {k: _decode(v, arrays) for k, v in o.items()}
    if tag == "tuple":
        return tuple(_decode(v, arrays) for v in o["v"])
    if tag == "set":
        return {_decode(v, arrays) for v in o["v"]}
    if tag == "map":
        return {_decode(k, arrays): _decode(v, arrays) for k, v in o["v"]}
    a = arrays[f"a{o['i']}"]
    if tag == "scalar":
        return a[()]
    if tag == "array":
        return a
    if tag == "image":
        img = Image.fromarray(a)
        return img if img.mode == o["mode"] else img.convert(o["mode"])
    raise ValueError(f"unknown tag {tag!r}")


def dump(session) -> bytes:
    arrays = []
    tree = {"format": FORMAT, "generated": session.result["generated"],
            **{f: _encode(getattr(session, f), arrays) for f in FIELDS}}
    meta = np.frombuffer(json.dumps(tree).encode(), np.uint8)
    buf = io.BytesIO()
    np.savez_compressed(buf, meta=meta, **{f"a{i}": a for i, a in enumerate(arrays)})
    return buf.getvalue()


def load(blob: bytes):
    """Rebuild the Session; pairing, karyogram, findings and images are recomputed."""
    from karyotype.PIPELINE.run import Session
    with np.load(io.BytesIO(blob), allow_pickle=False) as z:
        tree = json.loads(z["meta"].tobytes().decode())
        if tree.get("format") != FORMAT:
            raise ValueError("unsupported session format")
        cache = {n: z[n] for n in z.files if n != "meta"}
    s = Session.__new__(Session)
    for f in FIELDS:
        setattr(s, f, _decode(tree[f], cache))
    s.crops_cls = None                                  # only used while analysing
    s.result, s._images = None, {}
    s._recompute()
    s.result["generated"] = tree["generated"]            # reading a job back is not a new analysis
    return s
