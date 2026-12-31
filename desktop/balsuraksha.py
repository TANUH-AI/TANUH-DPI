"""Balsuraksha desktop app: the malnutrition pages; the analysis runs on the TANUH server."""
from desktop.launcher import ROOT, DesktopApp, main


def analyse(client, image) -> dict:
    api = "/malnutrition/api/v1"
    result = client.upload(api + "/analyze", [("front", "front" + image.suffix, image.read_bytes())])
    status, _, data = client.request("GET", f"{api}/sessions/{result['session_id']}/report.docx")
    if status != 200 or not data.startswith(b"PK"):
        raise RuntimeError(f"report.docx: HTTP {status}")
    return {"prediction": result["prediction"], "report_bytes": len(data)}


APP = DesktopApp(slug="Balsuraksha", title="Balsuraksha", prefix="/malnutrition", ui=ROOT / "malnutrition" / "ui" / "dist",
                 analyse=analyse)

if __name__ == "__main__":
    main(APP)
