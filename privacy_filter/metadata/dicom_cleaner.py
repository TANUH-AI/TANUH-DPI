"""
dicom_cleaner.py

DICOM metadata de-identification engine.

Implements a practical subset of the
DICOM PS3.15 Basic Application
Confidentiality Profile.

Responsibilities:

    remove PHI tags
    regenerate identifiers
    remove private tags
    normalize dates
    mark dataset as deidentified
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import pydicom
from pydicom.dataset import Dataset
from pydicom.uid import generate_uid

from ..schemas.core import (
    PHIEntity,
    PHISource,
    RedactionMethod,
    RedactionReport,
)

logger = logging.getLogger(__name__)


# ============================================================
# DICOM PHI TAGS
# ============================================================

PHI_TAGS = {

    "PatientName",
    "PatientID",
    "IssuerOfPatientID",
    "OtherPatientIDs",
    "OtherPatientNames",
    "PatientBirthDate",
    "PatientBirthTime",
    "PatientSex",
    "PatientAge",
    "PatientAddress",
    "PatientTelephoneNumbers",
    "AccessionNumber",
    "StudyID",
    "InstitutionName",
    "InstitutionAddress",
    "ReferringPhysicianName",
    "RequestingPhysician",
    "OperatorsName",
    "PerformingPhysicianName",
    "StationName",
    "DeviceSerialNumber",
    "ProtocolName",

}


UID_TAGS = {

    "StudyInstanceUID",

    "SeriesInstanceUID",

    "SOPInstanceUID",

}


NON_TEXT_VRS = {

    "DA",
    "DT",
    "TM",

    "AS",   # Age String — constrained format (e.g. "044Y"); "REDACTED" is invalid

    "IS",
    "DS",

    "FL",
    "FD",

    "SL",
    "SS",

    "UL",
    "US",

    "UI",
}


class DicomCleaner:
    """
    DICOM metadata deidentifier.

    Two engines:

    ``legacy`` (the default) keeps this cleaner's own behaviour: a curated
    PHI tag list, freshly random UIDs, date normalisation. Nothing about it
    changes in this seam.

    ``shared`` delegates to the public shared profile
    (TANUH-AI/dicom-deidentifier, ``dicom-v1``): allow-list tag
    removal, HMAC pseudonyms, deterministic 2.25 UID remapping, per-patient
    date shifts with time-of-day dropped, and an age cap. It needs the HMAC
    key pseudonyms derive from, and it is fail-closed — there is no option
    to keep private tags, skip UIDs or skip dates, so the three legacy flags
    must be left at their True defaults. The output is marked with
    ``PatientIdentityRemoved`` and ``DeidentificationMethod`` and left for
    the shared audit to verify.

    Which engine a deployment should run is an open decision (see
    docs/dicom-deidentifier-migration.md): the shared engine changes
    identifier and UID behaviour, and both sides need the same key for
    linkage. Until that is decided, ``legacy`` stays the default.
    """

    def __init__(
        self,
        regenerate_uids: bool = True,
        remove_private_tags: bool = True,
        scrub_dates: bool = True,
        engine: str = "legacy",
        key: bytes | None = None,
    ):

        if engine not in ("legacy", "shared"):
            raise ValueError(f"unknown engine {engine!r}: 'legacy' or 'shared'")

        if engine == "shared":
            if not (regenerate_uids and remove_private_tags and scrub_dates):
                raise ValueError(
                    "the shared engine is fail-closed: UIDs, private tags and dates "
                    "are always handled; the legacy flags cannot turn those off"
                )
            if isinstance(key, str):
                # A key read from an environment variable arrives as text.
                key = key.encode("utf-8")
            if not key:
                raise ValueError(
                    "the shared engine needs the HMAC key pseudonyms and date shifts "
                    "derive from; see privacy_filter/docs/dicom-deidentifier-migration.md"
                )

        self.regenerate_uids = regenerate_uids

        self.remove_private_tags = remove_private_tags

        self.scrub_dates = scrub_dates

        self.engine = engine

        self.key = key

    def clean(
        self,
        ds: Dataset,
    ) -> tuple[Dataset, RedactionReport]:
        """
        Deidentify DICOM dataset.
        """

        if self.engine == "shared":
            return self._clean_shared(ds)

        report = RedactionReport()

        self._scrub_phi_tags(
            ds,
            report,
        )

        if self.regenerate_uids:

            self._regenerate_uids(
                ds,
                report,
            )

        if self.remove_private_tags:

            self._remove_private_tags(
                ds,
                report,
            )

        if self.scrub_dates:

            self._normalize_dates(
                ds,
                report,
            )

        self._mark_deidentified(
            ds
        )

        return ds, report

    def clean_file(
        self,
        input_path: str | Path,
        output_path: str | Path,
    ) -> RedactionReport:
        """
        File helper.
        """

        ds = pydicom.dcmread(
            str(input_path),
            force=True,
        )

        ds, report = self.clean(
            ds
        )

        Path(
            output_path
        ).parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._ensure_file_meta(ds)

        ds.save_as(
            str(output_path),
            write_like_original=False,
        )

        return report

    def _clean_shared(
        self,
        ds: Dataset,
    ) -> tuple[Dataset, RedactionReport]:
        """
        De-identify under the shared Tanuh profile (dicom-v1).

        Raises ValueError for files the profile refuses (no PatientID to
        derive a pseudonym from, or the shared library missing): the caller
        is expected to fail that one file, never to pass it through.
        """

        try:

            from dicom_deidentifier.profile import PROFILE_VERSION, apply

            from dicom_deidentifier import __version__ as shared_version

        except ImportError as error:

            raise ValueError(

                "the shared engine requires dicom-deidentifier: "
                "pip install -r privacy_filter/requirements-dicom-deid.txt"

            ) from error

        try:

            result = apply(
                ds,
                self.key,
            )

        except Exception as error:

            # ProfileError and friends: the file cannot be de-identified under
            # the shared profile. Fail closed with a typed, catchable error
            # rather than letting an unfamiliar exception type escape.
            raise ValueError(

                f"the shared engine refused this file: {error}"

            ) from error

        ds.PatientIdentityRemoved = "YES"

        ds.DeidentificationMethod = (
            f"DICOM de-identification profile {PROFILE_VERSION} ({shared_version})"
        )

        # One entity per tag the profile touched, named by keyword only —
        # values never travel into a report.
        detected = [

            PHIEntity(

                label="dicom_metadata",

                confidence=1.0,

                source=PHISource.DICOM_TAG,

                metadata_key=keyword,

            )

            for keyword in (*result.removed_keywords, *result.replaced_keywords)

        ]

        methods = []

        if result.removed:
            methods.append(RedactionMethod.METADATA_STRIP)

        if result.uids_remapped:
            methods.append(RedactionMethod.UID_REGENERATION)

        report = RedactionReport(

            metadata_removed=result.removed,

            redaction_methods=methods,

            detected_phi=detected,

        )

        return ds, report

    @staticmethod
    def _ensure_file_meta(ds):
        """Guarantee the Dataset has a valid File Meta Information header."""
        from pydicom.uid import ExplicitVRLittleEndian, generate_uid

        if not hasattr(ds, "file_meta") or ds.file_meta is None:
            ds.file_meta = pydicom.Dataset()

        if not getattr(ds.file_meta, "TransferSyntaxUID", None):
            ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian

        if not getattr(ds.file_meta, "MediaStorageSOPClassUID", None):
            ds.file_meta.MediaStorageSOPClassUID = getattr(
                ds, "SOPClassUID", "1.2.840.10008.5.1.4.1.1.7"
            )

        if not getattr(ds.file_meta, "MediaStorageSOPInstanceUID", None):
            ds.file_meta.MediaStorageSOPInstanceUID = getattr(
                ds, "SOPInstanceUID", generate_uid()
            )

    def _scrub_phi_tags(
        self,
        ds: Dataset,
        report: RedactionReport,
    ):

        for tag in PHI_TAGS:

            if not hasattr(
                ds,
                tag,
            ):
                continue

            try:

                elem = ds.data_element(
                    tag
                )

                vr = (
                    elem.VR
                    if elem
                    else ""
                )

                replacement = (
                    ""
                    if vr in NON_TEXT_VRS
                    else "REDACTED"
                )

                setattr(
                    ds,
                    tag,
                    replacement,
                )

                report.metadata_removed += 1

                report.detected_phi.append(

                    PHIEntity(

                        label=tag,

                        confidence=1.0,

                        source=PHISource.DICOM_TAG,

                        metadata_key=tag,
                    )
                )

            except Exception:

                logger.warning(
                    "Failed cleaning tag: %s",
                    tag,
                )

    def _regenerate_uids(
        self,
        ds: Dataset,
        report: RedactionReport,
    ):

        for uid_tag in UID_TAGS:

            if not hasattr(
                ds,
                uid_tag,
            ):
                continue

            try:

                setattr(
                    ds,
                    uid_tag,
                    generate_uid(),
                )

                report.redaction_methods.append(
                    RedactionMethod.UID_REGENERATION
                )

            except Exception:

                logger.warning(
                    "UID regeneration failed: %s",
                    uid_tag,
                )

    def _remove_private_tags(
        self,
        ds: Dataset,
        report: RedactionReport,
    ):

        try:

            before = len(
                list(ds.iterall())
            )

            ds.remove_private_tags()

            after = len(
                list(ds.iterall())
            )

            removed = before - after

            report.metadata_removed += max(
                removed,
                0,
            )

            report.redaction_methods.append(
                RedactionMethod.METADATA_STRIP
            )

        except Exception as exc:

            logger.warning(
                "Private tag removal failed: %s",
                exc,
            )

    def _normalize_dates(
        self,
        ds: Dataset,
        report: RedactionReport,
    ):
        """
        Normalize dates.

        Replace with canonical safe date.
        """

        safe_date = "19000101"

        for elem in ds.iterall():

            try:

                if elem.VR != "DA":

                    continue

                elem.value = safe_date

            except Exception:

                continue

    def _mark_deidentified(
        self,
        ds: Dataset,
    ):

        ds.PatientIdentityRemoved = "YES"

        ds.BurnedInAnnotation = "NO"

        ds.DeidentificationMethod = (

            "MedDeID DICOM Cleaner | "
            "metadata scrub + "
            "UID regeneration + "
            "private tag removal"
        )