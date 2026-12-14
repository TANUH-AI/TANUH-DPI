"""Multi-page PDF report (Pillow only): summary + candidate findings, images, karyogram, chromosome table, pairs,
QC/limitations. Every page carries the research-prototype disclaimer."""
import datetime
import io

from PIL import Image, ImageDraw

from ..karyogram.placement import _font
from ..schema import DISCLAIMER

W, H, M = 1240, 1754, 80
TEAL, INK, MUT, AMBER = "#2f7f86", "#111827", "#64748b", "#b45309"
MODE_TEXT = {"trained": "trained model", "pretrained": "pretrained model (not fine-tuned)",
             "heuristic": "image-processing heuristic", "demo": "DEMO fallback (not a trained model)",
             "skipped": "not run"}


class _Doc:
    def __init__(self, filename):
        self.pages, self.filename = [], filename
        self.ft, self.fh, self.fb, self.fs, self.fx = _font(40, True), _font(26, True), _font(20), _font(17), _font(15)
        self.now = datetime.datetime.now()

    def page(self, title):
        p = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(p)
        d.rectangle([0, 0, W, 12], fill=TEAL)
        d.text((M, 40), title, fill=INK, font=self.ft)
        d.text((M, 96), f"File: {self.filename}   |   Generated: {self.now:%Y-%m-%d %H:%M}   |   page "
                        f"{len(self.pages) + 1}", fill=MUT, font=self.fx)
        d.text((M, H - 50), DISCLAIMER, fill="#94a3b8", font=_font(14))
        self.pages.append(p)
        self.p, self.d, self.y = p, d, 140
        return d

    def need(self, h, title):
        if self.y + h > H - 80:
            self.page(title)

    def text(self, s, font=None, fill=INK, indent=0, title="(cont.)"):
        font = font or self.fs
        for line in _wrap(self.d, s, font, W - 2 * M - indent):
            self.need(font.size + 8, title)
            self.d.text((M + indent, self.y), line, fill=fill, font=font)
            self.y += font.size + 8

    def heading(self, s):
        self.need(60, s)
        self.y += 10
        self.d.text((M, self.y), s, fill=TEAL, font=self.fh)
        self.y += 40

    def image(self, im, maxh):
        s = min((W - 2 * M) / im.width, maxh / im.height, 2.0)
        g = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        self.need(g.height + 10, "(cont.)")
        self.p.paste(g.convert("RGB"), (M, self.y))
        self.y += g.height + 16

    def bytes(self):
        b = io.BytesIO()
        self.pages[0].save(b, "PDF", save_all=True, append_images=self.pages[1:], resolution=150)
        return b.getvalue()


def _wrap(d, text, font, maxw):
    lines, cur = [], ""
    for word in str(text).split():
        t = f"{cur} {word}".strip()
        if not cur or d.textlength(t, font=font) <= maxw:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def build(result, images):
    """images: {"detected","masks","classified","karyogram"} PIL images."""
    doc = _Doc(result["filename"])
    ab, qc = result["abnormality"], result["qc"]
    doc.page("Karyotype Analysis Report")
    doc.heading("Candidate result (requires expert review)")
    doc.text(f"Candidate karyotype: {ab['karyotype_candidate']}", font=doc.fb)
    doc.text(f"Chromosomes analysed: {ab['total_count']} (expected 46)   |   Sex chromosomes: {ab['sex_chromosomes']}",
             font=doc.fb)
    if ab["findings"]:
        for f in ab["findings"]:
            doc.text(f"- [{f['confidence']} confidence] {f['description']}", fill=AMBER if f["confidence"] != "low"
                     else INK)
            for ev in f["evidence"][:4]:
                doc.text(f"   {ev}", font=doc.fx, fill=MUT, indent=30)
    else:
        doc.text("No numerical deviation detected in this cell.")
    if result.get("review_suggestions"):
        doc.heading("Review suggestions (not applied)")
        for s in result["review_suggestions"]:
            doc.text(f"- Chromosome {s['id']}: {s['from']} -> {s['to']}? {s['reason']}", font=doc.fx)
    doc.heading("Pipeline stages")
    for k, v in result["stages"].items():
        doc.text(f"{k}: {MODE_TEXT.get(v['mode'], v['mode'])}" + (f" - {v['model']}" if v.get("model") else "")
                 + (f" ({v['note']})" if v.get("note") else ""), font=doc.fx)
    doc.heading("Quality control")
    doc.text(", ".join(f"{k}: {v}" for k, v in qc.items()), font=doc.fx)
    if result["flags"]:
        doc.heading("Review flags")
        for fl in result["flags"]:
            doc.text(f"- {fl}", font=doc.fx)

    doc.page("Images")
    doc.heading("1. Detection (bounding boxes)")
    doc.image(images["detected"], 640)
    doc.heading("2. Masks: " + result["stages"]["segmentation"].get("note", ""))
    doc.image(images["masks"], 640)
    doc.page("Classification")
    doc.image(images["classified"], 900)
    doc.page("Karyogram")
    doc.image(images["karyogram"], 1400)

    doc.page("Chromosome table")
    cols = [("ID", 0), ("Class", 60), ("Conf", 140), ("Len px", 230), ("RL %", 330), ("CI", 420),
            ("Morphology", 500), ("Centromere", 680), ("Pair", 840), ("Mask", 960)]
    for name, x in cols:
        doc.d.text((M + x, doc.y), name, fill=MUT, font=_font(16, True))
    doc.y += 30
    for c in result["chromosomes"]:
        doc.need(26, "Chromosome table (cont.)")
        cl, mo, ce = c["classification"], c["morphology"], c["morphology"]["centromere"]
        vals = [c["id"], cl["label"] + ("*" if cl["source"] == "manual" else ""),
                "-" if cl["confidence"] is None else f"{cl['confidence']:.2f}", mo["length_px"],
                "-" if mo.get("relative_length") is None else f"{mo['relative_length']:.2f}",
                "-" if ce.get("centromeric_index") is None else f"{ce['centromeric_index']:.2f}",
                ce["morph_class"], ce["status"], c["pair"]["pair_id"] or c["pair"]["role"],
                (c.get("mask") or {}).get("status", "-")]
        fill = MUT if c.get("deleted") else INK
        for (_, x), v in zip(cols, vals):
            doc.d.text((M + x, doc.y), str(v), fill=fill, font=doc.fx)
        doc.y += 24
    doc.text("* manually corrected. CI = centromeric index p/(p+q), estimated from image geometry, not validated "
             "against expert ground truth. RL = relative length (% of haploid autosomal length).", font=doc.fx,
             fill=MUT)
    doc.heading("Putative homologue pairs")
    for p in result["pairs"]:
        doc.text(f"{p['pair_id']}: chromosomes {p['members'][0]} + {p['members'][1]}, score {p['score']:.2f}, "
                 f"{p['status']} - " + "; ".join(p["reasons"][:4]), font=doc.fx)
    if result.get("corrections"):
        doc.heading("Manual corrections applied")
        for c in result["corrections"]:
            doc.text(str({k: v for k, v in c.items() if k != "at"}), font=doc.fx)
    doc.heading("Limitations")
    for l in result["limitations"]:
        doc.text(f"- {l}", font=doc.fx)
    for n in ab.get("notes", []):
        doc.text(f"- {n}", font=doc.fx)
    return doc.bytes()
