"""Word (.docx) report, standard library + Pillow only: a .docx is a zip of WordprocessingML parts, written here by
hand so the backend needs no extra package. Same content as pdf.py (disclosures, candidate result and findings,
review suggestions, pipeline stages, QC, flags, the four images, chromosome table, putative pairs, corrections,
limitations). Every page footer carries the research-prototype disclaimer and the page number."""
import datetime
import io
import zipfile
from xml.sax.saxutils import escape

from PIL import Image

from ..schema import DISCLAIMER

TITLE = "Karyotyping report and findings"
DISCLOSURES = ("AI generated", "Research use only", "Not an approved tool", "Should not be used for clinical judgement")
TEAL, INK, MUT, AMBER, ORANGE, LINE, HEAD_BG = "2F7F86", "111827", "64748B", "B45309", "C2410C", "D5DCE3", "E3F1F1"
MODE_TEXT = {"trained": "trained model", "pretrained": "pretrained model (not fine-tuned)",
             "heuristic": "image-processing heuristic", "demo": "DEMO fallback (not a trained model)",
             "skipped": "not run"}
MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

PAGE_W, PAGE_H, MARGIN = 11906, 16838, 1134          # A4 in twips (1/20 pt), 2 cm margins
TEXT_W = PAGE_W - 2 * MARGIN                          # 9638 twips = 6.69 in
EMU_PER_TWIP = 635
MAX_IMG_PX = 2400                                     # larger images are downscaled to keep the file small
TWIP_PER_PX = 15                                      # 96 dpi; images are never drawn larger than 2x this

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
# Code points that XML 1.0 does not allow: control characters except tab / LF / CR, lone surrogates, U+FFFE, U+FFFF.
_BAD = dict.fromkeys([*range(0x00, 0x09), 0x0B, 0x0C, *range(0x0E, 0x20), *range(0xD800, 0xE000), 0xFFFE, 0xFFFF])


def _t(s):
    return escape(str(s).translate(_BAD))


def _run(text, bold=False, italic=False, color=None, size=None):
    """One text run; size in points. Element order follows the OOXML schema (b, i, color, sz)."""
    rpr = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "") + (f'<w:color w:val="{color}"/>' if color else "")
    if size:
        rpr += f'<w:sz w:val="{round(size * 2)}"/><w:szCs w:val="{round(size * 2)}"/>'
    return f'<w:r>{f"<w:rPr>{rpr}</w:rPr>" if rpr else ""}<w:t xml:space="preserve">{_t(text)}</w:t></w:r>'


def _para(runs, style=None, keep_next=False, page_break=False, border_left=None, shade=None, before=None, after=None,
          indent=0, hanging=0, align=None):
    ppr = f'<w:pStyle w:val="{style}"/>' if style else ""
    ppr += ("<w:keepNext/>" if keep_next else "") + ("<w:pageBreakBefore/>" if page_break else "")
    if border_left:
        ppr += f'<w:pBdr><w:left w:val="single" w:sz="24" w:space="8" w:color="{border_left}"/></w:pBdr>'
    if shade:
        ppr += f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>'
    if before is not None or after is not None:
        ppr += ("<w:spacing" + (f' w:before="{before}"' if before is not None else "")
                + (f' w:after="{after}"' if after is not None else "") + "/>")
    if indent or hanging:
        ppr += f'<w:ind w:left="{indent}"' + (f' w:hanging="{hanging}"' if hanging else "") + "/>"
    if align:
        ppr += f'<w:jc w:val="{align}"/>'
    return f'<w:p>{f"<w:pPr>{ppr}</w:pPr>" if ppr else ""}{"".join(runs)}</w:p>'


class _Docx:
    def __init__(self):
        self.body, self.media = [], []                # media: (file name, png bytes, relationship id)

    def p(self, *runs, **kw):
        self.body.append(_para(runs, **kw))

    def text(self, s, color=INK, size=None, bold=False, **kw):
        self.p(_run(s, bold=bold, color=color, size=size), **kw)

    def bullet(self, s, color=INK, size=None, level=0):
        left = 360 + 360 * level
        self.p(_run("• ", color=MUT, size=size), _run(s, color=color, size=size), indent=left, hanging=200,
               after=40)

    def heading(self, s, level=1, page_break=False):
        self.p(_run(s), style=f"Heading{level}", page_break=page_break)

    def image(self, im, max_h):
        """Inline PNG, scaled to the text width and at most max_h twips high."""
        if im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGB")
        if max(im.size) > MAX_IMG_PX:
            im = im.copy()
            im.thumbnail((MAX_IMG_PX, MAX_IMG_PX), Image.LANCZOS)
        b = io.BytesIO()
        im.save(b, "PNG")
        n = len(self.media) + 1
        rid = f"rIdImg{n}"
        self.media.append((f"image{n}.png", b.getvalue(), rid))
        s = min(TEXT_W / im.width, max_h / im.height, 2 * TWIP_PER_PX)
        cx, cy = round(im.width * s * EMU_PER_TWIP), round(im.height * s * EMU_PER_TWIP)
        drawing = (
            f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{n}" name="Picture {n}"/><wp:cNvGraphicFramePr>'
            f'<a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{n}" name="image{n}.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            f'</wp:inline></w:drawing></w:r>')
        self.body.append(_para([drawing], align="center", after=120))

    def table(self, header, rows, widths, size=8, muted=()):
        """Simple grid table; the header row repeats on every page. muted: row indexes drawn in grey."""
        border = "".join(f'<w:{e} w:val="single" w:sz="4" w:space="0" w:color="{LINE}"/>'
                         for e in ("top", "left", "bottom", "right", "insideH", "insideV"))
        out = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{border}</w:tblBorders>'
               '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="60" w:type="dxa"/>'
               '<w:right w:w="60" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>'
               + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]

        def row(cells, head=False, color=INK):
            trpr = "<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>" if head else "<w:trPr><w:cantSplit/></w:trPr>"
            tcs = "".join(
                f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>'
                + (f'<w:shd w:val="clear" w:color="auto" w:fill="{HEAD_BG}"/>' if head else "") + "</w:tcPr>"
                + _para([_run(v, bold=head, color=TEAL if head else color, size=size)], before=20, after=20)
                + "</w:tc>" for v, w in zip(cells, widths))
            return f"<w:tr>{trpr}{tcs}</w:tr>"

        out.append(row(header, head=True))
        out += [row([str(v) for v in r], color=MUT if i in muted else INK) for i, r in enumerate(rows)]
        out.append("</w:tbl>")
        self.body.append("".join(out))
        self.p(after=60)                              # Word needs a paragraph between consecutive tables

    # ---------------------------------------------------------------------------------------------- package
    def bytes(self):
        n_img = len(self.media)
        sect = (f'<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter"/>'
                f'<w:pgSz w:w="{PAGE_W}" w:h="{PAGE_H}"/><w:pgMar w:top="{MARGIN}" w:right="{MARGIN}" '
                f'w:bottom="{MARGIN}" w:left="{MARGIN}" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')
        document = f'{XML_HEAD}<w:document {NS}><w:body>{"".join(self.body)}{sect}</w:body></w:document>'
        doc_rels = (f'{XML_HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rIdStyles" Type="{REL}/styles" Target="styles.xml"/>'
                    f'<Relationship Id="rIdFooter" Type="{REL}/footer" Target="footer1.xml"/>'
                    + "".join(f'<Relationship Id="{rid}" Type="{REL}/image" Target="media/{name}"/>'
                              for name, _, rid in self.media) + "</Relationships>")
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", _CONTENT_TYPES)
            z.writestr("_rels/.rels", _ROOT_RELS)
            z.writestr("docProps/core.xml", _core())
            z.writestr("docProps/app.xml", _APP)
            z.writestr("word/document.xml", document)
            z.writestr("word/_rels/document.xml.rels", doc_rels)
            z.writestr("word/styles.xml", _STYLES)
            z.writestr("word/footer1.xml", _footer())
            for name, data, _ in self.media:
                z.writestr(f"word/media/{name}", data, compress_type=zipfile.ZIP_STORED)   # PNG is compressed
        assert n_img == len(self.media)
        return b.getvalue()


_CONTENT_TYPES = (
    f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/footer1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>')
_ROOT_RELS = (
    f'{XML_HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/'
    'core-properties" Target="docProps/core.xml"/>'
    f'<Relationship Id="rId3" Type="{REL}/extended-properties" Target="docProps/app.xml"/></Relationships>')
_APP = (f'{XML_HEAD}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        '<Application>KaryoAI (research prototype)</Application></Properties>')


def _style(sid, name, size, color, before, after, outline=None, bold=True):
    ppr = f'<w:keepNext/><w:spacing w:before="{before}" w:after="{after}"/>' + (
        f'<w:outlineLvl w:val="{outline}"/>' if outline is not None else "")
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/>'
            f'<w:next w:val="Normal"/><w:qFormat/><w:pPr>{ppr}</w:pPr><w:rPr>{"<w:b/>" if bold else ""}'
            f'<w:color w:val="{color}"/><w:sz w:val="{size * 2}"/><w:szCs w:val="{size * 2}"/></w:rPr></w:style>')


_STYLES = (
    f'{XML_HEAD}<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/>'
    f'<w:color w:val="{INK}"/><w:sz w:val="20"/><w:szCs w:val="20"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="80" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
    '</w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:qFormat/></w:style>'
    + _style("Title", "Title", 20, INK, 0, 60)
    + _style("Heading1", "heading 1", 14, TEAL, 280, 100, outline=0)
    + _style("Heading2", "heading 2", 12, INK, 200, 80, outline=1)
    + "</w:styles>")


def _core():
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (f'{XML_HEAD}<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_t(TITLE)}</dc:title><dc:creator>KaryoAI (research prototype)</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')


def _footer():
    small = '<w:rPr><w:color w:val="94A3B8"/><w:sz w:val="14"/><w:szCs w:val="14"/></w:rPr>'
    # page number only: a NUMPAGES total keeps its cached value in viewers that do not update fields
    page = (f'<w:r>{small}<w:t xml:space="preserve">Page </w:t></w:r><w:fldSimple w:instr=" PAGE "><w:r>{small}'
            f'<w:t>1</w:t></w:r></w:fldSimple>')
    return (f'{XML_HEAD}<w:ftr {NS}><w:p><w:pPr><w:pBdr><w:top w:val="single" w:sz="4" w:space="4" '
            f'w:color="{LINE}"/></w:pBdr><w:spacing w:after="0"/></w:pPr><w:r>{small}'
            f'<w:t xml:space="preserve">{_t(DISCLAIMER)}</w:t></w:r></w:p>'
            f'<w:p><w:pPr><w:spacing w:after="0"/><w:jc w:val="right"/></w:pPr>{page}</w:p></w:ftr>')


def _f2(v):
    return "-" if v is None else f"{v:.2f}"


def build(result, images):
    """result: pipeline result dict (schema karyo-result/1.0); images: {"detected","masks","classified","karyogram"}
    PIL images. Returns the .docx bytes."""
    d = _Docx()
    ab, qc, stages = result.get("abnormality") or {}, result.get("qc") or {}, result.get("stages") or {}
    now = datetime.datetime.now()

    d.p(_run(TITLE), style="Title")
    d.text(f"File: {result.get('filename', '')}   |   Generated: {now:%Y-%m-%d %H:%M}", color=MUT, size=9, after=160)
    d.p(_run("Disclosures: ", bold=True, color=ORANGE), _run(" · ".join(DISCLOSURES), color=ORANGE),
        border_left=ORANGE, shade="FFF7ED", before=60, after=200)

    d.heading("Candidate result (requires expert review)")
    d.p(_run("Candidate karyotype: ", bold=True, size=12), _run(ab.get("karyotype_candidate", "-"), bold=True,
                                                                  color=TEAL, size=12))
    d.text(f"Chromosomes analysed: {ab.get('total_count', '-')} (expected 46)   |   Sex chromosomes: "
           f"{ab.get('sex_chromosomes', '-')}")
    findings = ab.get("findings") or []
    if findings:
        d.heading("Findings (candidates)", level=2)
        for f in findings:
            conf = f.get("confidence", "?")
            d.p(_run("• ", color=MUT), _run(f"[{conf} confidence] ", bold=True,
                                                         color=AMBER if conf != "low" else INK),
                _run(f.get("description", "")), indent=360, hanging=200, after=40)
            for ev in (f.get("evidence") or [])[:4]:
                d.bullet(ev, color=MUT, size=9, level=1)
    else:
        d.text("No numerical deviation detected in this cell.")
    if result.get("review_suggestions"):
        d.heading("Review suggestions (not applied)", level=2)
        for s in result["review_suggestions"]:
            d.bullet(f"Chromosome {s.get('id')}: {s.get('from')} -> {s.get('to')}? {s.get('reason', '')}", size=9)

    d.heading("Pipeline stages")
    d.table(["Stage", "Mode", "Model / note"],
            [[k, MODE_TEXT.get(v.get("mode"), v.get("mode")),
              " ".join(x for x in (v.get("model") or "", f"({v['note']})" if v.get("note") else "") if x) or "-"]
             for k, v in stages.items()], [1900, 2600, TEXT_W - 4500], size=8.5)
    d.heading("Quality control")
    qc_items = list(qc.items())
    half = (len(qc_items) + 1) // 2
    left, right = qc_items[:half], qc_items[half:] + [("", "")] * (2 * half - len(qc_items))
    d.table(["Measure", "Value", "Measure", "Value"],
            [[a, "-" if b is None else b, c, "-" if e is None else e] for (a, b), (c, e) in zip(left, right)],
            [3219, 1600, 3219, 1600], size=8.5)
    if result.get("flags"):
        d.heading("Review flags")
        for fl in result["flags"]:
            d.bullet(fl, size=9)

    d.heading("Images", page_break=True)
    d.heading("1. Detection (bounding boxes)", level=2)
    d.image(images["detected"], 6000)
    d.heading("2. Masks: " + (stages.get("segmentation") or {}).get("note", ""), level=2)
    d.image(images["masks"], 6000)
    d.heading("3. Classification", page_break=True)
    d.image(images["classified"], 12000)
    d.heading("4. Karyogram", page_break=True)
    d.image(images["karyogram"], 12600)

    d.heading("Chromosome table", page_break=True)
    rows, muted = [], []
    for i, c in enumerate(result.get("chromosomes") or []):
        cl, mo = c.get("classification") or {}, c.get("morphology") or {}
        ce, pr = mo.get("centromere") or {}, c.get("pair") or {}
        rows.append([c.get("id"), str(cl.get("label", "-")) + ("*" if cl.get("source") == "manual" else ""),
                     _f2(cl.get("confidence")), mo.get("length_px", "-"), _f2(mo.get("relative_length")),
                     _f2(ce.get("centromeric_index")), ce.get("morph_class", "-"), ce.get("status", "-"),
                     pr.get("pair_id") or pr.get("role") or "-", (c.get("mask") or {}).get("status", "-")])
        if c.get("deleted"):
            muted.append(i)
    d.table(["ID", "Class", "Conf", "Len px", "RL %", "CI", "Morphology", "Centromere", "Pair", "Mask"], rows,
            [600, 800, 800, 900, 800, 800, 1300, 1300, 1338, 1000], muted=muted)
    d.text("* manually corrected. Grey rows were excluded by the reviewer. CI = centromeric index p/(p+q), estimated "
           "from image geometry, not validated against expert ground truth. RL = relative length (% of haploid "
           "autosomal length).", color=MUT, size=8.5)

    if result.get("pairs"):
        d.heading("Putative homologue pairs")
        d.table(["Pair", "Chromosomes", "Score", "Status", "Reasons"],
                [[p.get("pair_id"), " + ".join(str(m) for m in p.get("members", [])), _f2(p.get("score")),
                  p.get("status", "-"), "; ".join((p.get("reasons") or [])[:4])] for p in result["pairs"]],
                [900, 1300, 800, 1200, TEXT_W - 4200])
    if result.get("corrections"):
        d.heading("Manual corrections applied")
        for c in result["corrections"]:
            d.bullet(", ".join(f"{k}: {v}" for k, v in c.items() if k != "at"), size=9)
    d.heading("Limitations")
    for item in list(result.get("limitations") or []) + list(ab.get("notes") or []):
        d.bullet(item, size=9)
    return d.bytes()
