"""Model files (about 480 MB) are not in git. karyotype/models.sha256 lists them; this module checks them and, when
KARYOTYPE_MODELS_URI=gs://bucket/prefix is set, downloads the missing ones into karyotype/MODELS/.

    python -m karyotype.weights            # check (and download); exit 1 if anything is missing or wrong
"""
import hashlib
import logging
import os
import sys
import tempfile
import threading
from pathlib import Path

log = logging.getLogger("karyotype.weights")
HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "models.sha256"
MODELS = HERE / "MODELS"
_OK = {}
_LOCK = threading.Lock()


class WeightsError(RuntimeError):
    pass


def manifest():
    out = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            digest, name = line.split(None, 1)
            out[name.strip().lstrip("*")] = digest
    return out


def present() -> bool:
    return all((MODELS / name).is_file() for name in manifest())


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _matches(path: Path, want: str) -> bool:
    """True if the file has the wanted hash. Remembered until the file changes."""
    if not path.is_file():
        return False
    stat = path.stat()
    sig = (stat.st_size, stat.st_mtime_ns, want)
    if _OK.get(path) != sig:
        if _digest(path) != want:
            return False
        _OK[path] = sig
    return True


def _download(uri: str, name: str, target: Path) -> None:
    from google.cloud import storage as gcs
    bucket, _, prefix = uri[5:].partition("/")
    blob = "/".join(p for p in (prefix.strip("/"), name) if p)
    gcs.Client().bucket(bucket).blob(blob).download_to_filename(str(target))


def _fetch(uri: str, name: str, dest: Path, want: str) -> None:
    """Download next to the destination and move into place only if the hash is right."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".part")
    os.close(handle)                                    # unique even when two workers share the folder
    tmp = Path(tmp_name)
    try:
        log.info("downloading %s", name)
        try:
            _download(uri, name, tmp)
        except Exception as exc:
            raise WeightsError(f"could not download {name}: {type(exc).__name__}") from exc
        if _digest(tmp) != want:
            raise WeightsError(f"the downloaded file has the wrong hash: {name}")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def ensure() -> None:
    """Make sure every listed file is there and has the listed hash, downloading it if a source is configured (this
    also replaces the files of a previous model version). Raises WeightsError otherwise."""
    uri = os.getenv("KARYOTYPE_MODELS_URI", "").strip()
    with _LOCK:
        for name, want in manifest().items():
            path = MODELS / name
            if _matches(path, want):
                continue
            if not uri.startswith("gs://"):
                problem = "has the wrong hash" if path.is_file() else "is missing"
                raise WeightsError(f"model file {name} {problem} (and KARYOTYPE_MODELS_URI is not set)")
            _fetch(uri, name, path, want)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        ensure()
    except WeightsError as exc:
        sys.exit(str(exc))
    print(f"{len(manifest())} model files OK")
