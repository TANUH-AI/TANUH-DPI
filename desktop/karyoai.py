"""KaryoAI desktop app: the karyotype pages; the analysis runs on the TANUH server."""
import time

from desktop.launcher import ROOT, DesktopApp, main


def analyse(client, image) -> dict:
    api = "/karyotype/api/v1"
    job = client.upload(api + "/jobs", [("file", "selftest" + image.suffix, image.read_bytes())])["job_id"]
    give_up = time.monotonic() + 600
    while (state := client.json("GET", f"{api}/jobs/{job}"))["status"] not in ("complete", "error"):
        if time.monotonic() > give_up:
            raise RuntimeError("no result after 10 minutes")
        time.sleep(1.5)
    if state["status"] == "error":
        raise RuntimeError(state.get("message") or "the analysis failed")
    result = client.json("GET", f"{api}/jobs/{job}/results?view=summary")
    status, _, data = client.request("GET", f"{api}/jobs/{job}/files/report.docx")
    if status != 200 or not data.startswith(b"PK"):
        raise RuntimeError(f"report.docx: HTTP {status}")
    return {"total_count": result["total_count"], "karyotype_candidate": result["karyotype_candidate"], "report_bytes": len(data)}


APP = DesktopApp(slug="KaryoAI", title="KaryoAI", prefix="/karyotype", ui=ROOT / "karyotype" / "ui" / "dist", analyse=analyse)

if __name__ == "__main__":
    main(APP)
