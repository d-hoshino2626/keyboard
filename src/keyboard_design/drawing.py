"""配列の確認用図面(概要SVGと原寸PDF)を生成する。"""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from .layout import Key, bounds
from .schema import SIDES, Design, Side

HALF_GAP_MM = 40  # 概要図で左右を離す距離。設計値ではない
MARGIN_MM = 12
SWITCH_MM = 14  # MXスイッチ位置の目安として描く四角。製造用の寸法ではない

STYLE = """
  .bg { fill: #ffffff } .cap { fill: #f4f5f7; stroke: #3b4252; stroke-width: .4 }
  .thumb { fill: #dfeaf6 } .enc { fill: #fff6df; stroke-dasharray: 1.5 1 }
  text { font-family: "Hiragino Sans", "Noto Sans CJK JP", "Yu Gothic", IPAGothic, sans-serif;
         fill: #1f2430; text-anchor: middle }
  .leg { font-size: 4.4px } .id { font-size: 2.1px; fill: #667085 }
  .ttl { font-size: 6px; font-weight: bold } .note { font-size: 3.6px; fill: #475467 }
"""


def overview_svg(design: Design, halves: dict[Side, list[Key]]) -> str:
    boxes = {s: bounds(halves[s]) for s in SIDES}
    left, right = boxes["left"], boxes["right"]
    width_l, width_r = left[2] - left[0], right[2] - right[0]
    height = max(b[3] - b[1] for b in boxes.values())
    top = 24
    total_w = MARGIN_MM * 2 + width_l + HALF_GAP_MM + width_r
    total_h = top + height + 26
    offsets = {
        "left": (MARGIN_MM - left[0], top - left[1]),
        "right": (MARGIN_MM + width_l + HALF_GAP_MM - right[0], top - right[1]),
    }
    n_keys = sum(k.kind == "key" for s in SIDES for k in halves[s])
    n_enc = sum(k.kind == "encoder" for s in SIDES for k in halves[s])
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w:.2f}mm" height="{total_h:.2f}mm"'
        f' viewBox="0 0 {total_w:.2f} {total_h:.2f}">',
        f"<style>{STYLE}</style>",
        f'<rect class="bg" width="{total_w:.2f}" height="{total_h:.2f}"/>',
        f'<text class="ttl" x="{total_w / 2:.2f}" y="10">{escape(design.keyboard.name)}'
        f" 配列案({n_keys}キー + エンコーダー位置{n_enc}か所)</text>",
    ]
    names = {"left": "左手側", "right": "右手側"}
    for side in SIDES:
        ox, oy = offsets[side]
        b = boxes[side]
        cx = ox + (b[0] + b[2]) / 2
        out.append(f'<text class="note" x="{cx:.2f}" y="18">{names[side]}</text>')
        for k in halves[side]:
            x, y = k.x + ox, k.y + oy
            css = "cap enc" if k.kind == "encoder" else "cap"
            css += " thumb" if "_T" in k.id else ""
            if k.kind == "encoder":
                shape = f'<circle class="{css}" cx="{x:.3f}" cy="{y:.3f}" r="{k.width / 2:.3f}"/>'
            else:
                shape = (
                    f'<rect class="{css}" x="{x - k.width / 2:.3f}" y="{y - k.height / 2:.3f}"'
                    f' width="{k.width:.3f}" height="{k.height:.3f}" rx="1.5"'
                    f' transform="rotate({k.rotation:g} {x:.3f} {y:.3f})"/>'
                )
            out.append(shape)
            out.append(f'<text class="leg" x="{x:.2f}" y="{y + 1:.2f}">{escape(k.legend)}</text>')
            out.append(f'<text class="id" x="{x:.2f}" y="{y + 6:.2f}">{k.id[2:]}</text>')
        out.append(
            f'<text class="note" x="{cx:.2f}" y="{top + height + 8:.2f}">'
            f"キー外周 {b[2] - b[0]:.1f} x {b[3] - b[1]:.1f} mm(ケースは含まない)</text>"
        )
    out.append(
        f'<text class="note" x="{total_w / 2:.2f}" y="{total_h - 7:.2f}">'
        "青: 親指キー / 黄の破線: エンコーダー位置(採用未決定) / 刻印は暫定</text>"
    )
    return "\n".join([*out, "</svg>", ""])


def print_pdf(design: Design, halves: dict[Side, list[Key]]) -> bytes:
    """A4横に片手ずつ原寸で描く。フォントを埋め込まずに済むよう文字は英数字だけにする。"""
    page = landscape(A4)
    page_w, page_h = page[0] / mm, page[1] / mm
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=page, invariant=1)
    canvas.setTitle(f"{design.keyboard.name} 1:1 layout")
    for side in SIDES:
        keys = halves[side]
        x0, y0, x1, y1 = bounds(keys)
        if x1 - x0 > page_w - 20 or y1 - y0 > page_h - 60:
            raise ValueError(f"{side}: 原寸ではA4に収まりません")
        canvas.setFont("Helvetica-Bold", 14)
        canvas.drawString(15 * mm, (page_h - 17) * mm, f"{design.keyboard.name}  {side.upper()}")
        canvas.setFont("Helvetica", 10)
        canvas.drawString(15 * mm, (page_h - 24) * mm, "Print at 100% / Actual size (A4 landscape)")
        ox, top = (page_w - (x1 - x0)) / 2 - x0, page_h - 34
        for k in keys:
            canvas.saveState()
            # PDFはyが上向き、回転は反時計回りが正
            canvas.translate((k.x + ox) * mm, (top - (k.y - y0)) * mm)
            canvas.saveState()
            canvas.rotate(-k.rotation)
            if k.kind == "encoder":
                canvas.setDash(3, 2)
                canvas.circle(0, 0, k.width / 2 * mm)
            else:
                w, h = k.width * mm, k.height * mm
                canvas.roundRect(-w / 2, -h / 2, w, h, 1.5 * mm)
                canvas.setStrokeGray(0.75)
                canvas.rect(
                    -SWITCH_MM / 2 * mm, -SWITCH_MM / 2 * mm, SWITCH_MM * mm, SWITCH_MM * mm
                )
            canvas.restoreState()
            canvas.setFont("Helvetica", 12)
            canvas.drawCentredString(0, -1.5 * mm, k.legend)
            canvas.restoreState()
        bx = (page_w - 100) / 2
        canvas.line(bx * mm, 16 * mm, (bx + 100) * mm, 16 * mm)
        for i in range(11):
            tick = 3 if i % 5 == 0 else 1.5
            canvas.line((bx + i * 10) * mm, 16 * mm, (bx + i * 10) * mm, (16 + tick) * mm)
        canvas.drawCentredString(
            page_w / 2 * mm, 10 * mm, "Check with a ruler: this line is 100 mm"
        )
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()
