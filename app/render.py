"""Turns Pixel's design specs into real 1080x1080 SVG graphics (viewable + downloadable)."""
import textwrap
from html import escape


def _wrap(text, width):
    return textwrap.wrap(str(text or ""), width=width)[:4]


def graphic_svg(spec: dict) -> str:
    bg1, bg2 = spec.get("bg_from", "#4f46e5"), spec.get("bg_to", "#0f172a")
    acc, fg = spec.get("accent", "#facc15"), spec.get("text_color", "#ffffff")
    layout = spec.get("layout", "center")
    head = _wrap(spec.get("headline", ""), 16)
    sub = _wrap(spec.get("subline", ""), 34)
    cta = escape(str(spec.get("cta", "")))[:40]
    brand = escape(str(spec.get("brand", "")))[:40]
    emoji = escape(str(spec.get("emoji", "")))[:4]
    anchor, x = ("start", 90) if layout == "split" else ("middle", 540)
    y0 = 330 if emoji else 260
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1080" viewBox="0 0 1080 1080">',
             f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{bg1}"/>'
             f'<stop offset="1" stop-color="{bg2}"/></linearGradient></defs>',
             '<rect width="1080" height="1080" fill="url(#g)"/>',
             f'<circle cx="930" cy="150" r="220" fill="{acc}" opacity="0.18"/>',
             f'<circle cx="120" cy="980" r="260" fill="{acc}" opacity="0.12"/>']
    if layout == "badge":
        parts.append(f'<rect x="90" y="90" width="900" height="900" rx="60" fill="none" stroke="{acc}" stroke-width="10"/>')
    if layout == "split":
        parts.append(f'<rect x="60" y="200" width="14" height="560" fill="{acc}"/>')
    if emoji:
        parts.append(f'<text x="{x}" y="250" font-size="140" text-anchor="{anchor}">{emoji}</text>')
    for i, line in enumerate(head):
        parts.append(f'<text x="{x}" y="{y0 + 40 + i * 104}" font-family="Arial Black, Arial, sans-serif" font-size="92" '
                     f'font-weight="900" fill="{fg}" text-anchor="{anchor}">{escape(line)}</text>')
    ys = y0 + 60 + len(head) * 104
    for i, line in enumerate(sub):
        parts.append(f'<text x="{x}" y="{ys + i * 56}" font-family="Arial, sans-serif" font-size="44" fill="{fg}" '
                     f'opacity="0.9" text-anchor="{anchor}">{escape(line)}</text>')
    if cta:
        w = max(260, 30 * len(cta) + 80)
        cx = x - w / 2 if anchor == "middle" else x
        parts.append(f'<rect x="{cx}" y="860" width="{w}" height="96" rx="48" fill="{acc}"/>')
        parts.append(f'<text x="{cx + w / 2}" y="922" font-family="Arial, sans-serif" font-size="42" font-weight="700" '
                     f'fill="{bg2}" text-anchor="middle">{cta}</text>')
    if brand:
        parts.append(f'<text x="540" y="1040" font-family="Arial, sans-serif" font-size="30" fill="{fg}" opacity="0.7" '
                     f'text-anchor="middle">{brand}</text>')
    parts.append("</svg>")
    return "".join(parts)
