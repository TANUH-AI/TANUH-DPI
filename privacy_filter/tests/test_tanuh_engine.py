"""Tests for the tanuh engine of DicomCleaner, on synthetic DICOMs only.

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
    "tanuh_deidentifier",
    reason="tanuh engine not installed: pip install -r requirements-tanuh.txt",
)

from privacy_filter.metadata.dicom_cleaner import DicomCleaner  # noqa: E402
from tanuh_deidentifier.audit import audit_bytes  # noqa: E402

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
        ds, report = DicomCleaner(engine="tanuh", key=KEY).clean(_dicom_with_phi())
        cleaned.append((ds, report))
    return cleaned


def test_tanuh_engine_pseudonymises_and_passes_shared_audit():
    (ds, report), _ = _cleaned_twice()

    assert str(ds.PatientID).startswith("P-") and len(str(ds.PatientID)) == 18
    assert str(ds.PatientName) == str(ds.PatientID)
    assert "PatientBirthDate" not in ds
    assert "InstitutionName" not in ds
    assert "StudyTime" not in ds
    assert str(ds.PatientAge) == "085Y"  # capped by the shared profile
    assert report.metadata_removed > 0
    assert str(ds.PatientIdentityRemoved) == "YES"
    assert str(ds.DeidentificationMethod).startswith("Tanuh shared profile tanuh-dicom-v1")

    buf = io.BytesIO()
    ds.save_as(buf, enforce_file_format=True)
    result = audit_bytes(buf.getvalue(), "dpi-tanuh-output")
    assert result.ok, [f.code for f in result.findings]


def test_tanuh_engine_uids_deterministic():
    (ds1, _), (ds2, _) = _cleaned_twice()
    assert str(ds1.StudyInstanceUID) == str(ds2.StudyInstanceUID)
    assert str(ds1.StudyInstanceUID).startswith("2.25.")
    # Random every time was the legacy behaviour; the shared profile is deterministic.


def test_tanuh_engine_key_makes_a_difference():
    ds, _ = DicomCleaner(engine="tanuh", key=b"a-different-key-entirely").clean(
        _dicom_with_phi()
    )
    (ds1, _) = _cleaned_twice()[0]
    assert str(ds.PatientID) != str(ds1.PatientID)


def test_tanuh_engine_refuses_missing_key_and_disabled_flags():
    with pytest.raises(ValueError, match="HMAC key"):
        DicomCleaner(engine="tanuh")
    with pytest.raises(ValueError, match="fail-closed"):
        DicomCleaner(engine="tanuh", key=KEY, remove_private_tags=False)
    with pytest.raises(ValueError, match="unknown engine"):
        DicomCleaner(engine="gpu")  # type: ignore[arg-type]


def test_legacy_engine_is_still_the_default_and_behaves_as_before():
    """The default construction must keep the legacy path's behaviour."""
    cleaner = DicomCleaner()
    assert cleaner.engine == "legacy"
    ds, report = cleaner.clean(_dicom_with_phi())
    # Legacy regenerates UIDs randomly (two cleans differ) and canonicalises dates.
    other, _ = DicomCleaner().clean(_dicom_with_phi())
    assert str(ds.StudyInstanceUID) != str(other.StudyInstanceUID)
    assert str(ds.StudyDate) == "19000101"
    assert report.metadata_removed > 0
    assert str(ds.DeidentificationMethod).startswith("MedDeID")
