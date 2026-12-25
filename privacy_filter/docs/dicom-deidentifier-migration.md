# Migrating the DPI DICOM cleaner onto the shared Tanuh profile

Status: **seam merged-ready, default unchanged, decision open.** This document is for
whoever picks this up.

## What is already done

`DicomCleaner` (`privacy_filter/metadata/dicom_cleaner.py`) has a second engine:

```python
from privacy_filter.metadata.dicom_cleaner import DicomCleaner

cleaner = DicomCleaner(engine="shared", key=HMAC_KEY)
ds, report = cleaner.clean(ds)
```

- `engine="legacy"` (the default) is the existing cleaner, untouched — same tag list,
  random UIDs, `19000101` canonical dates. Registry wiring, GUI, API and desktop builds
  behave exactly as before.
- `engine="shared"` delegates to **TANUH-AI/dicom-deidentifier** (`dicom-v1`, the
  same profile the data lake conforms to — the lake's CI already verifies against it):
  allow-list tag removal, HMAC-SHA256 pseudonyms (`P-…`) for PatientID/PatientName,
  deterministic `2.25.` UID remapping (same study in ⇒ same UIDs out), per-patient date
  shift within ±182 days with time-of-day dropped, age capped at 85, Type 2 tags kept
  present, and the output marked with `PatientIdentityRemoved` /
  `DeidentificationMethod`.
- The shared engine is fail-closed: the legacy flags (`regenerate_uids`,
  `remove_private_tags`, `scrub_dates`) cannot turn anything off, and it refuses to
  construct without the HMAC key.
- `privacy_filter/requirements-dicom-deid.txt` holds the dependency (private repo, pinned to
  the release tag). It is deliberately **not** in the core `requirements.txt`, so the
  desktop/executable builds never need credentials for a private repository.
- Tests: `privacy_filter/tests/test_shared_engine.py` (5 tests, synthetic data only,
  skipped with an install hint when the extra is absent). They cover pseudonymisation +
  shared-audit round-trip, UID determinism, key sensitivity, fail-closed refusals, and a
  legacy-default guard.

Run them:

```bash
.venv/bin/pip install -r privacy_filter/requirements-dicom-deid.txt
.venv/bin/python -m pytest privacy_filter/tests/test_shared_engine.py
```

## What the next owner needs to decide

1. **Key custody (the blocker for flipping the default).** The shared engine's pseudonyms
   and date shifts derive from an HMAC key. If DPI-processed images must link to the
   lake's pseudonyms (or to labels held elsewhere), both sides must hold the *same* key —
   this is the lake's open "whose salt" decision (ING-5 depends on it). Where DPI gets
   its key (env var? secret manager? per-deployment?) is not decided here.
2. **Behaviour changes the flip implies.** UIDs become deterministic (today every clean
   produces fresh random UIDs — confirm nothing downstream relies on that randomness);
   dates become shifted-but-real instead of `19000101`; time-of-day disappears; the
   `RedactionReport` gains only summary counts today (decide whether the shared
   profile's per-tag counts should populate `detected_phi` entries).
3. **Burned-in text.** The shared tool has an OCR review queue (`_review/`) for
   burned-in pixel text; DPI has its own pytesseract/paddle waterfall. Which one owns
   DICOM pixels post-migration is open.
4. **Verifying in CI.** DPI's workflows are build-oriented and have no test job; the
   private-repo dependency also needs a token (see how the data lake's guarded
   `conformance` job does it: `TANUH_GH_PAT` secret + `DEID_CONFORMANCE_ENABLED`
   variable).

## Known issues in the legacy engine (found in review, out of scope here)

The shared engine avoids both by construction; fixing them in legacy is the owner's call:

1. **`clean_file` keeps the original SOP Instance UID in the file header.**
   `_regenerate_uids` rewrites `SOPInstanceUID` on the dataset, but `_ensure_file_meta`
   leaves an existing `MediaStorageSOPInstanceUID` untouched — so a file read from disk
   carries its original instance UID in the header, which links the output back to the
   source record.
2. **`_mark_deidentified` always writes `BurnedInAnnotation = "NO"`**, even when the
   source said `YES`. The shared profile keeps the tag as-is precisely so a declared
   burned-in annotation stays visible for review.

## Reference

- Shared profile implementation: TANUH-AI/dicom-deidentifier (private),
  `src/dicom_deidentifier/profile.py`; releases tagged `v0.1.x`.
- The lake's verify-first conformance tests: TANUH-AI/tanuh-data-lake,
  `tests/test_deid_conformance.py` (merged 2026-12-04).
