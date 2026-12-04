"""Guards the legacy cleaner's default behaviour; runs without any optional dependency.

This file deliberately does not import tanuh_deidentifier: the legacy engine is the
default everywhere, so its guard must run in every environment, including the ones
( desktop builds, plain checkouts ) that never install the private shared library.
"""

from __future__ import annotations

from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian

from privacy_filter.metadata.dicom_cleaner import DicomCleaner

STUDY_UID = "1.2.826.0.1.3680043.8.498.1234"


def _dicom_with_phi() -> Dataset:
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.6.1"
    file_meta.MediaStorageSOPInstanceUID = STUDY_UID + ".9"
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = Dataset()
    ds.file_meta = file_meta
    ds.SOPClassUID = file_meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = file_meta.MediaStorageSOPInstanceUID
    ds.PatientName = "TEST^PATIENT^DPI"
    ds.PatientID = "DPI-0001"
    ds.PatientBirthDate = "19850505"
    ds.StudyDate = "20260301"
    ds.StudyInstanceUID = STUDY_UID
    ds.Modality = "US"
    return ds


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


def test_constructor_rejects_unknown_engine_without_optional_dependency():
    import pytest

    with pytest.raises(ValueError, match="unknown engine"):
        DicomCleaner(engine="gpu")  # type: ignore[arg-type]
