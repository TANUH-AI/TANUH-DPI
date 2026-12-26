import gzip
import io
import json
import math
import re
import warnings
from typing import Optional

from PIL import Image

_PIL_OPEN = Image.open      # Pillow's own, taken before anything (ultralytics) can patch it


def image_pixels(raw: bytes) -> Optional[float]:
    """Width x height from the image header, without decoding the pixels. None when Pillow cannot read the header (the
    worker then reports the file as unreadable); infinity when Pillow itself refuses the size as a decompression bomb."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with _PIL_OPEN(io.BytesIO(raw)) as img:
                width, height = img.size
    except Image.DecompressionBombError:
        return math.inf
    except Exception:
        return None
    return float(width) * float(height)


def clean(o):
    """JSON-safe copy: numpy scalars / arrays -> Python, NaN / inf -> None (browsers reject NaN in JSON)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, (str, int, bool)) or o is None:
        return o
    if hasattr(o, "tolist"):
        return clean(o.tolist())
    if hasattr(o, "item"):
        return clean(o.item())
    return str(o)


def to_json(obj, indent=None):
    try:
        return json.dumps(obj, allow_nan=False, indent=indent).encode()
    except (TypeError, ValueError):
        return json.dumps(clean(obj), allow_nan=False, indent=indent).encode()


def pack(result) -> bytes:
    return gzip.compress(to_json(result), 4)


def unpack(blob: bytes):
    return json.loads(gzip.decompress(blob))


def safe_name(filename, suffix):
    base = re.sub(r"\.[^.]+$", "", str(filename or "karyotype"))
    base = re.sub(r"[^\w.-]+", "_", base, flags=re.ASCII).strip("._") or "karyotype"
    return base[:80] + suffix


def summarize(result, job_id):
    """Compact view for other systems: the answer without masks, probabilities, profiles or images."""
    ab = result.get("abnormality") or {}
    chroms = []
    for c in result.get("chromosomes", []):
        cl = c.get("classification") or {}
        cen = (c.get("morphology") or {}).get("centromere") or {}
        chroms.append({
            "id": c.get("id"), "box": c.get("box"), "excluded": bool(c.get("deleted")),
            "class": cl.get("label"), "class_confidence": cl.get("confidence"), "class_source": cl.get("source"),
            "pair_id": (c.get("pair") or {}).get("pair_id"),
            "centromeric_index": cen.get("centromeric_index"), "centromere_status": cen.get("status"),
            "flags": c.get("flags", []),
        })
    files = f"/karyotype/api/v1/jobs/{job_id}/files"
    return {
        "schema_version": result.get("schema_version"), "view": "summary", "job_id": job_id,
        "filename": result.get("filename"),
        "image": {k: (result.get("image") or {}).get(k) for k in ("width", "height")},
        "karyotype_candidate": ab.get("karyotype_candidate"), "total_count": ab.get("total_count"),
        "expected_total": ab.get("expected_total"), "sex_chromosomes": ab.get("sex_chromosomes"),
        "findings": ab.get("findings", []), "requires_expert_review": True, "disclaimer": ab.get("disclaimer"),
        "class_counts": result.get("class_counts"),
        "pairs": [{"pair_id": p.get("pair_id"), "class": p.get("class"), "members": p.get("members"),
                   "status": p.get("status"), "score": p.get("score")} for p in result.get("pairs", [])],
        "chromosomes": chroms, "qc": result.get("qc"), "flags": result.get("flags", []),
        "limitations": result.get("limitations", []),
        "models": {k: {"mode": v.get("mode"), "model": v.get("model")} for k, v in (result.get("stages") or {}).items()},
        "links": {"result_json": f"{files}/result.json", "report_docx": f"{files}/report.docx",
                  "draft_docx": f"{files}/draft.docx",
                  "report_pdf": f"{files}/report.pdf", "karyogram_png": f"{files}/karyogram.png"},
    }
