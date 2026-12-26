"""Editable draft of a cytogenetics report (.docx): patient and specimen fields left blank, the AI's candidate result
filled in as a starting point, and sign-off lines. The reviewer edits it in Word into the final report."""
import datetime

from .docx import INK, MUT, ORANGE, TEAL, HEAD_BG, LINE, TEXT_W, _Docx, _para, _run

TITLE = "Cytogenetics report (DRAFT)"
BLANK = "[to be completed]"
SEX = {"XX": "female", "XY": "male"}


def _blank():
    return _run(BLANK, color=ORANGE, size=10)


def _form(d, rows, label_w=3200, height=0):
    """Two-column form: shaded labels on the left, values (or blanks) on the right."""
    border = "".join(f'<w:{e} w:val="single" w:sz="4" w:space="0" w:color="{LINE}"/>'
                     for e in ("top", "left", "bottom", "right", "insideH", "insideV"))
    widths = (label_w, TEXT_W - label_w)
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="{TEXT_W}" w:type="dxa"/><w:tblBorders>{border}</w:tblBorders>'
           '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="80" w:type="dxa"/>'
           '<w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>'
           + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
    for label, value in rows:
        trpr = "<w:trPr><w:cantSplit/>" + (f'<w:trHeight w:val="{height}"/>' if height else "") + "</w:trPr>"
        value_run = _blank() if value is None else _run(value, color=INK, size=10)
        out.append(
            f"<w:tr>{trpr}"
            f'<w:tc><w:tcPr><w:tcW w:w="{widths[0]}" w:type="dxa"/><w:shd w:val="clear" w:color="auto" '
            f'w:fill="{HEAD_BG}"/></w:tcPr>{_para([_run(label, bold=True, color=TEAL, size=10)], before=40, after=40)}</w:tc>'
            f'<w:tc><w:tcPr><w:tcW w:w="{widths[1]}" w:type="dxa"/></w:tcPr>'
            f'{_para([value_run], before=40, after=40)}</w:tc></w:tr>')
    out.append("</w:tbl>")
    d.body.append("".join(out))
    d.p(after=60)


def _interpretation(ab):
    findings, n = ab.get("findings") or [], ab.get("total_count")
    sex = SEX.get(ab.get("sex_chromosomes"))
    cand = ab.get("karyotype_candidate", "-")
    if not findings and n == 46 and sex:
        return (f"Suggested: apparently normal {sex} karyotype in the metaphase analysed (AI candidate {cand}). "
                "To be confirmed by the reviewer on further metaphases.")
    return ("Suggested: the AI proposes the candidate findings listed above. They are not confirmed and must be "
            "checked on further metaphases before anything is reported.")


def build(result, images):
    """result: pipeline result dict (karyo-result/1.0); images: PIL images, "karyogram" is used. Returns .docx bytes."""
    d = _Docx()
    ab = result.get("abnormality") or {}
    now = datetime.datetime.now()

    d.p(_run(TITLE), style="Title")
    d.text(f"Draft prepared {now:%Y-%m-%d %H:%M} from an AI-assisted analysis (KaryoAI).", color=MUT, size=9, after=120)
    d.p(_run("DRAFT. ", bold=True, color=ORANGE),
        _run("Prepared automatically as a starting point. It must be reviewed, corrected and signed by a qualified "
             "cytogeneticist before use. Text marked " + BLANK + " is for the reviewer to fill in.", color=ORANGE),
        border_left=ORANGE, shade="FFF7ED", before=60, after=200)

    d.heading("1. Patient and specimen")
    _form(d, [("Patient name", None), ("Patient ID / lab number", None), ("Age / sex", None),
              ("Referring clinician", None), ("Clinical indication", None), ("Specimen type", None),
              ("Date received", None), ("Date reported", None)])

    d.heading("2. Method")
    d.text(f"G-banded metaphase chromosome analysis. One metaphase image was analysed with AI assistance (KaryoAI); "
           f"{ab.get('total_count', '-')} chromosomes were detected.")
    _form(d, [("Band level", None), ("Metaphases counted / analysed / karyotyped", None)])

    d.heading("3. Result")
    _form(d, [("Karyotype proposed by the AI", f"{ab.get('karyotype_candidate', '-')} (candidate, not confirmed)"),
              ("Karyotype (ISCN, final)", None)])

    d.heading("4. Findings")
    findings = ab.get("findings") or []
    if findings:
        d.text("Candidate findings proposed by the AI:", bold=True)
        for f in findings:
            d.bullet(f"{f.get('description', '')} ({f.get('confidence', '?')} confidence)")
    else:
        d.text("The AI found no numerical deviation in the metaphase analysed. Structural changes are not reliably "
               "detected by the AI.")
    d.p(_run("Reviewer findings: ", bold=True), _blank(), before=120)

    d.heading("5. Interpretation")
    d.text(_interpretation(ab), color=MUT)
    d.p(_blank())

    d.heading("6. Recommendations")
    d.p(_blank())

    if images.get("karyogram") is not None:
        d.heading("7. Karyogram (AI draft)")
        d.image(images["karyogram"], 11000)
        d.text("Karyogram arranged by the AI; check every chromosome and pair before use.", color=MUT, size=9)

    d.heading("Sign-off")
    _form(d, [("Analysed by (name, signature, date)", None), ("Checked by (name, signature, date)", None),
              ("Authorised by (name, signature, date)", None)], label_w=3600, height=560)
    return d.bytes()
