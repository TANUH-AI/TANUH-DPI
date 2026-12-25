"""Tests for the shared engine of DicomCleaner, on synthetic DICOMs only.

Every dataset here is built in code from fabricated values. The tests skip,
with a pointer to the install command, when the optional dependency is not
installed — the core suite and the desktop builds never need it.
"""

from __future__ import annotations

import io

import pydicom
import pytest
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian

pytest.importorskip(
    "dicom_deidentifier",
    reason="shared engine not installed: pip install -r requirements-dicom-deid.txt",
)

from privacy_filter.metadata.dicom_cleaner import DicomCleaner  # noqa: E402
from privacy_filter.schemas.core import RedactionMethod  # noqa: E402
from dicom_deidentifier.audit import audit_bytes  # noqa: E402

KEY = b"dpi-test-key-0123456789abcdef"
STUDY_UID = "1.2.826.0.1.3680043.8.498.1234"
SOP_UID = "1.2.826.0.1.3680043.8.498.5678"


def _dicom_with_phi() -> Dataset:
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.6.1"
    file_meta.MediaStorageSOPInstanceUID = SOP_UID
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = Dataset()
    ds.file_meta = file_meta
    ds.SOPClassUID = file_meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = SOP_UID
    ds.PatientName = "TEST^PATIENT^DPI"
    ds.PatientID = "DPI-0001"
    ds.PatientBirthDate = "19850505"
    ds.PatientSex = "F"
    ds.PatientAge = "092Y"
    ds.StudyDate = "20260301"
    ds.StudyTime = "093000"
    ds.AcquisitionDateTime = "20260301093000"
    ds.InstitutionName = "Test Hospital"
    ds.AccessionNumber = "ACC-42"
    ds.StudyInstanceUID = STUDY_UID
    ds.SeriesInstanceUID = STUDY_UID + ".1"
    ds.Modality = "US"
    ds.BurnedInAnnotation = "NO"
    return ds


def _cleaned_twice():
    cleaned = []
    for _ in range(2):
        ds, report = DicomCleaner(engine="shared", key=KEY).clean(_dicom_with_phi())
        cleaned.append((ds, report))
    return cleaned


def test_shared_engine_pseudonymises_and_passes_shared_audit():
    (ds, report), _ = _cleaned_twice()

    assert str(ds.PatientID).startswith("P-") and len(str(ds.PatientID)) == 18
    assert str(ds.PatientName) == str(ds.PatientID)
    assert "PatientBirthDate" not in ds
    assert "InstitutionName" not in ds
    assert "StudyTime" not in ds
    assert str(ds.PatientAge) == "085Y"  # capped by the shared profile
    assert report.metadata_removed > 0
    assert str(ds.PatientIdentityRemoved) == "YES"
    assert str(ds.DeidentificationMethod).startswith("DICOM de-identification profile dicom-v1")

    buf = io.BytesIO()
    ds.save_as(buf, enforce_file_format=True)
    result = audit_bytes(buf.getvalue(), "dpi-shared-output")
    assert result.ok, [f.code for f in result.findings]


def test_shared_engine_uids_deterministic():
    (ds1, _), (ds2, _) = _cleaned_twice()
    assert str(ds1.StudyInstanceUID) == str(ds2.StudyInstanceUID)
    assert str(ds1.StudyInstanceUID).startswith("2.25.")
    # Random every time was the legacy behaviour; the shared profile is deterministic.


def test_shared_engine_key_makes_a_difference():
    ds, _ = DicomCleaner(engine="shared", key=b"a-different-key-entirely").clean(
        _dicom_with_phi()
    )
    (ds1, _) = _cleaned_twice()[0]
    assert str(ds.PatientID) != str(ds1.PatientID)


def test_shared_engine_refuses_missing_key_and_disabled_flags():
    with pytest.raises(ValueError, match="HMAC key"):
        DicomCleaner(engine="shared")
    with pytest.raises(ValueError, match="fail-closed"):
        DicomCleaner(engine="shared", key=KEY, remove_private_tags=False)


def test_shared_engine_accepts_a_text_key():
    """A key read from an environment variable arrives as str and must work."""
    cleaner = DicomCleaner(engine="shared", key="a-text-key-from-env")
    ds, _ = cleaner.clean(_dicom_with_phi())
    assert str(ds.PatientID).startswith("P-")
    same = DicomCleaner(engine="shared", key="a-text-key-from-env").clean(_dicom_with_phi())[0]
    assert str(same.PatientID) == str(ds.PatientID)


def test_shared_engine_cleans_dataset_without_file_meta():
    """In-memory datasets carry no file header; the engine must not crash on them."""
    ds = Dataset()
    ds.PatientID = "NO-META-1"
    ds.PatientName = "TEST^NOMETA"
    ds.Modality = "US"
    ds.StudyDate = "20260301"
    cleaned, _ = DicomCleaner(engine="shared", key=KEY).clean(ds)
    assert str(cleaned.PatientID).startswith("P-")
    assert len(str(cleaned.StudyDate)) == 8


def test_shared_engine_refuses_file_without_patient_id():
    """No PatientID means no pseudonym; the file must be refused, not passed through."""
    ds = _dicom_with_phi()
    del ds.PatientID
    del ds.PatientName
    with pytest.raises(ValueError, match="refused this file"):
        DicomCleaner(engine="shared", key=KEY).clean(ds)


def test_shared_engine_report_names_tags_but_no_values():
    _, report = DicomCleaner(engine="shared", key=KEY).clean(_dicom_with_phi())
    keys = [e.metadata_key for e in report.detected_phi]
    assert "InstitutionName" in keys
    assert "PatientID" in keys
    rendered = str(report)
    for secret in ("TEST^PATIENT", "DPI-0001", "Test Hospital", "19850505", "20260301"):
        assert secret not in rendered
    assert RedactionMethod.UID_REGENERATION in report.redaction_methods


def test_shared_engine_report_is_honest_when_no_uids_present():
    ds = Dataset()
    ds.PatientID = "NO-UID-1"
    ds.Modality = "US"
    _, report = DicomCleaner(engine="shared", key=KEY).clean(ds)
    assert RedactionMethod.UID_REGENERATION not in report.redaction_methods
    assert RedactionMethod.METADATA_STRIP not in report.redaction_methods  # nothing removed
