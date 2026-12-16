"""One PDF for the reviewed sales copy, research, artwork and quoted package totals."""

import json
import textwrap
from pathlib import Path
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont, ImageColor
from .db import Deliverable
from .plans import prices

FONT = Path(__file__).parent / "fonts" / "DejaVuSans.ttf"
BOLD = FONT.with_name("DejaVuSans-Bold.ttf")


def artwork(s):
    a, b = [
        ImageColor.getrgb(s.get(k) or v)
        for k, v in (("bg_from", "#4338ca"), ("bg_to", "#111827"))
    ]
    im = Image.new("RGB", (1080, 1080))
    draw = ImageDraw.Draw(im)
    for y in range(1080):
        draw.line(
            (0, y, 1080, y),
            fill=tuple(round(x + (z - x) * y / 1080) for x, z in zip(a, b)),
        )
    fg, accent = s.get("text_color", "#ffffff"), s.get("accent", "#ffce55")
    draw.ellipse((775, -150, 1230, 305), outline=accent, width=8)
    draw.ellipse((-140, 855, 205, 1200), outline=accent, width=8)
    for field, y, size, width, lines in [
        ("brand", 120, 34, 40, 1),
        ("headline", 390, 86, 17, 4),
        ("subline", 716, 44, 35, 4),
        ("cta", 948, 42, 38, 1),
    ]:
        value = "\n".join(textwrap.wrap(str(s.get(field) or ""), width)[:lines])
        while size > 14:
            font = ImageFont.truetype(str(BOLD if field == "headline" else FONT), size)
            if draw.multiline_textbbox((0, 0), value, font=font)[2] < 940:
                break
            size -= 2
        draw.multiline_text(
            (540, y),
            value,
            font=font,
            anchor="mm",
            align="center",
            fill=accent if field == "cta" else fg,
        )
    return im


class Packet(FPDF):
    def header(self):
        self.set_fill_color(27, 34, 70)
        self.rect(0, 0, 210, 23, "F")
        self.set_text_color(255, 255, 255)
        self.set_font("Studio", "B", 13)
        self.set_xy(17, 7)
        self.cell(0, 9, "LocalLift AI    /    Social content studio")
        self.set_xy(17, 32)

    def footer(self):
        self.set_y(-16)
        self.set_font("Studio", "", 9)
        self.set_text_color(87, 98, 126)
        self.cell(
            0,
            8,
            f"LocalLift AI    •    Riga, Latvia                                      Proposal {self.pid}     /     {self.page_no()}",
            align="C",
        )

    def block(self, value, size=11, bold=False):
        self.set_text_color(*(62, 58, 172) if bold else (29, 41, 67))
        self.set_font("Studio", "B" if bold else "", size)
        self.multi_cell(
            0, size * 0.53, str(value).strip(), new_x="LMARGIN", new_y="NEXT", align="L"
        )
        self.ln(3)


def packet(db, p, lead, offer):
    pdf = Packet()
    pdf.pid = p.id
    pdf.set_margins(17, 32, 17)
    pdf.set_auto_page_break(True, 22)
    pdf.add_font("Studio", "", str(FONT))
    pdf.add_font("Studio", "B", str(BOLD))
    pdf.add_page()
    pdf.block(p.title, 21, True)
    pdf.block(
        "Prepared for "
        + lead.company
        + "  •  "
        + (lead.location or lead.industry or "")
    )
    pdf.block("About our agency", 14, True)
    pdf.block(
        "We research local audiences and create ready-to-publish visuals and captions. You stay in control of posting and keep your passwords private."
    )
    audit = json.loads(p.audit or "{}")
    pdf.block("Research and opportunities", 14, True)
    pdf.block(audit.get("summary") or lead.research_summary or lead.industry)
    for point in (audit.get("opportunities") or [])[:3]:
        pdf.block("•  " + str(point))
    pdf.block("Our proposal", 14, True)
    pdf.block(p.body)
    pdf.add_page()
    pdf.block("Creative preview", 19, True)
    d = db.query(Deliverable).filter_by(proposal_id=p.id, kind="graphic").first()
    if not d:
        raise ValueError("A proposal graphic is required.")
    pdf.image(artwork(json.loads(d.spec_json)), x=55, w=100)
    pdf.ln(5)
    pdf.block(offer.caption if offer else d.body)
    if pdf.get_y() > 202:
        pdf.add_page()
    if p.sent_at and p.sent_by != "Boss":
        pdf.block("Original terms", 15, True)
        pdf.block(f"{p.package}   •   {p.price}")
        pdf.block(
            "This is an archive copy. Confirm current packages with the agency before registering."
        )
        return bytes(pdf.output())
    pdf.block("Studio  /  Choose your term", 15, True)
    pdf.block(
        "Five original graphics and five captions per full week. One pair each weekday, starting on activation. Request edits in your portal."
    )
    for m, cents in prices(db, offer).items():
        pdf.block(
            f"{m} month{'s' if m > 1 else ''}     •     EUR {cents / 100:.2f} total     /     EUR {cents / 100 / m:.2f} per month",
            10,
            True,
        )
    pdf.block(
        "Accept using the email link, then register and choose your term. No automatic renewal.",
        10,
    )
    return bytes(pdf.output())
