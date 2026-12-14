"""KaryoAI: chromosome karyotyping service for TANUH DPI.  Research prototype, not a diagnostic device."""
import os
from pathlib import Path

# The pipeline looks for MODELS/ under KARYO_ROOT. Pin it to this folder; never pip-install at request time.
os.environ.setdefault("KARYO_ROOT", str(Path(__file__).resolve().parent))
os.environ.setdefault("YOLO_AUTOINSTALL", "false")
os.environ.setdefault("YOLO_OFFLINE", "true")
