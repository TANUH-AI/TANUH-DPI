"""Karyogram placement: standard order 1-22, X, Y; putative homologue pairs side by side; unpaired and extra copies
placed after the pairs in the same class cell (never dropped); unknown labels get their own row.
All chromosome images share one scale so lengths stay comparable. Every placement keeps the chromosome id, so the
UI/report can link karyogram slot <-> source box <-> mask <-> classification <-> pair.
"""
from PIL import Image, ImageDraw, ImageFont

from ..schema import CLASSES, AUTOSOMES

ROWS = [["1", "2", "3", "4", "5"], ["6", "7", "8", "9", "10", "11", "12"],
        ["13", "14", "15", "16", "17", "18"], ["19", "20", "21", "22", "X", "Y"]]
TARGET_H = 120            # px height of the longest chromosome
MAX_PER_LINE = 4          # chromosome images per line inside one class cell before wrapping
AMBER, GREY, INK, TEAL, RED = "#b45309", "#94a3b8", "#334155", "#0f766e", "#dc2626"


def _font(size, bold=False):
    for p in ((r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf"),
              r"C:\Windows\Fonts\arial.ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def expected_count(label):
    return 2 if label in AUTOSOMES else "1-2" if label == "X" else "0-1" if label == "Y" else 0


def cells(chromosomes, pairs):
    """Schema KARYO_CELLs (every active chromosome exactly once)."""
    active = [c for c in chromosomes if not c.get("deleted")]
    by = {}
    for c in active:
        by.setdefault(c["classification"]["label"], []).append(c)
    labels = CLASSES + sorted(set(by) - set(CLASSES))
    out = []
    for lab in labels:
        mem = by.get(lab, [])
        cp = [p for p in pairs if p["class"] == lab]
        paired = [i for p in cp for i in p["members"]]
        unp = [c["id"] for c in mem if c["pair"]["role"] == "unpaired" and c["id"] not in paired]
        ext = [c["id"] for c in mem if c["pair"]["role"] == "extra" and c["id"] not in paired]
        order = paired + unp + ext
        rest = [c["id"] for c in mem if c["id"] not in order]          # defensive: nothing is ever dropped
        out.append({"class": lab, "expected": expected_count(lab), "count": len(mem),
                    "pairs": [p["pair_id"] for p in cp], "unpaired": unp + rest, "extra": ext,
                    "members": order + rest})
    return out


def _nominal_t(c, align_t):
    """Fraction (from p-ter) at which chromosome c is hung on the row's centromere line."""
    if align_t and c["id"] in align_t and align_t[c["id"]] is not None:
        return float(min(0.95, max(0.05, align_t[c["id"]])))
    return 0.5


def render(chromosomes, pairs, crops, title=None, align_t=None):
    """crops: {id: PIL.Image 'L'} upright chromosome images (straightened, p-ter at top when oriented; already flipped
    by the orientation step where needed). align_t: {id: fraction from p-ter at which the chromosome is hung on its
    row's centromere line} (measured centromere, else the class-typical position; None = middle).
    Returns (image, placements {id: [x, y, w, h]}, cells)."""
    kcells = cells(chromosomes, pairs)
    byid = {c["id"]: c for c in chromosomes}
    pair_of = {i: p for p in pairs for i in p["members"]}
    maxh = max((im.height for im in crops.values()), default=60)
    sc = min(2.0, TARGET_H / max(maxh, 1))
    size = {i: (max(1, round(im.width * sc)), max(1, round(im.height * sc))) for i, im in crops.items()}
    tn = {i: _nominal_t(byid[i], align_t) for i in crops if i in byid}
    gap_in, gap_unit, pad, lab_h, M, base_w, line_gap = 4, 14, 12, 46, 24, 110, 12
    rows = [list(r) for r in ROWS]
    known = {c for r in rows for c in r}
    extra_labels = [k["class"] for k in kcells if k["class"] not in known and k["count"]]
    if extra_labels:
        rows.append(extra_labels)
    kc = {k["class"]: k for k in kcells}

    def units(k):
        u, seen = [], set()
        for i in k["members"]:
            if i in seen:
                continue
            p = pair_of.get(i)
            if p:
                u.append(p["members"]); seen |= set(p["members"])
            else:
                u.append([i]); seen.add(i)
        return u

    def up(i):
        return tn[i] * size[i][1]

    def down(i):
        return (1 - tn[i]) * size[i][1]

    layout, placements, guides, line0, baseline = [], {}, [], set(), {}
    y, width = M + (34 if title else 0), 0
    for row in rows:
        specs = []
        for lab in row:
            k = kc.get(lab, {"class": lab, "members": [], "count": 0, "expected": expected_count(lab)})
            lines, cur, cur_n = [], [], 0
            for u in units(k):
                if cur and cur_n + len(u) > MAX_PER_LINE:
                    lines.append(cur); cur, cur_n = [], 0
                cur.append(u); cur_n += len(u)
            lines.append(cur)

            def lw(line):
                return sum(sum(size[i][0] for i in u) + gap_in * (len(u) - 1) for u in line)                     + gap_unit * max(0, len(line) - 1)
            cw = max(base_w, max(lw(l) for l in lines) + 2 * pad)
            specs.append((lab, k, lines, cw))
        # first line of every cell hangs on one centromere line per row; wrapped lines align inside their cell
        up0 = max([up(i) for _, _, lines, _ in specs for u in lines[0] for i in u] or [TARGET_H // 4])
        down0 = max([down(i) for _, _, lines, _ in specs for u in lines[0] for i in u] or [TARGET_H // 4])
        cell_h = []
        for lab, k, lines, cw in specs:
            h = up0 + down0
            for line in lines[1:]:
                h += line_gap + max(up(i) for u in line for i in u) + max(down(i) for u in line for i in u)
            cell_h.append(h)
        content = int(round(max(cell_h)))
        row_h = content + lab_h
        x = M
        for lab, k, lines, cw in specs:
            for li, line in enumerate(lines):
                if li == 0:
                    cen_y, ly = y + up0, y + up0 + down0
                else:
                    u_l = max(up(i) for u in line for i in u)
                    d_l = max(down(i) for u in line for i in u)
                    cen_y = ly + line_gap + u_l
                    ly = cen_y + d_l
                xx = x + pad
                for u in line:
                    for j, i in enumerate(u):
                        w, h = size[i]
                        placements[i] = [xx, round(cen_y - up(i)), w, h]
                        if li == 0:
                            line0.add(i); baseline[i] = y + content
                        xx += w + (gap_in if j < len(u) - 1 else 0)
                    xx += gap_unit
            layout.append((lab, k, x, cw, y + content))
            x += cw
        guides.append((y + up0, M, x))
        width = max(width, x + M)
        y += row_h
    W, H = max(int(width), 600), int(y + M + 64)
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    fb, fs = _font(16, True), _font(12)
    if title:
        d.text((M, 12), title, fill=INK, font=_font(18, True))
    for gy, gx1, gx2 in guides:                          # faint centromere guide line of each row
        for gx in range(int(gx1), int(gx2), 8):
            d.line([(gx, gy), (gx + 3, gy)], fill="#e2e8f0", width=1)
    for i, (x, yy, w, h) in placements.items():
        img.paste(crops[i].resize((w, h), Image.BICUBIC).convert("RGB"), (x, yy))
        c = byid[i]
        role = c["pair"]["role"]
        if role == "extra":
            d.rectangle([x - 2, yy - 2, x + w + 1, yy + h + 1], outline=AMBER, width=2)
            d.text((x + w - 6, yy - 14), "+", fill=AMBER, font=fb)
        cen = c["morphology"]["centromere"]
        td = (c["morphology"].get("orientation") or {}).get("t_display", cen.get("t"))
        if c.get("_oriented") and td is not None and cen["status"] != "unmeasurable":
            ty = yy + td * h
            col = RED if cen["status"] == "estimated" else AMBER
            tri = [(x - 7, ty - 4), (x - 1, ty), (x - 7, ty + 4)]
            d.polygon(tri, fill=col if cen["status"] == "estimated" else None, outline=col)
        d.text((x, (baseline[i] + 1) if i in line0 else (yy + h + 1)), str(i), fill=GREY, font=fs)
    for p in pairs:
        a, b = p["members"]
        if a in placements and b in placements:
            xa, ya, wa, ha = placements[a]
            xb, yb, wb, hb = placements[b]
            yb_ = (baseline[a] + 16) if a in line0 and b in line0 else max(ya + ha, yb + hb) + 14
            col = TEAL if p["status"] == "confident" else AMBER
            d.line([(xa, yb_), (xb + wb, yb_)], fill=col, width=2)
    for lab, k, x, cw, base in layout:
        exp = k.get("expected", 2)
        cnt = k.get("count", 0)
        dev = (isinstance(exp, int) and cnt != exp) or (lab == "X" and cnt not in (1, 2)) or (lab == "Y" and cnt > 1)
        text = f"{lab} ({cnt})" if dev else lab
        tw = d.textlength(text, font=fb)
        d.text((x + cw / 2 - tw / 2, base + 24), text, fill=AMBER if dev else INK, font=fb)
    d.text((M, H - 58), "Teal bar = putative homologue pair; amber bar = ambiguous pair; amber box '+' = extra copy; "
                        "grey number = chromosome id.", fill="#64748b", font=fs)
    d.text((M, H - 40), "Red triangle = estimated centromere, hollow amber = uncertain (image geometry, not validated). "
                        "Chromosomes straightened, p arm up, q arm down.", fill="#64748b", font=fs)
    d.text((M, H - 22), "Amber class label: copy count differs from expected. Review prompt only, not a diagnosis.",
           fill=AMBER, font=fs)
    return img, placements, kcells
