"""Make the A4 keypad labels. Requires reportlab, fonttools and Noto Sans SC.

Run python tools/print_fn.py on Windows with the Noto Sans SC system font.
Alternatively, pass --font pointing to the variable TrueType font from
https://fonts.google.com/noto/specimen/Noto+Sans+SC (NotoSansSC[wght].ttf).
A pre-generated copy ships with the firmware.
"""
import argparse
from io import BytesIO
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont as PrintFont
from reportlab.pdfgen.canvas import Canvas

VERSION = "V22.2"
DEST = Path(__file__).resolve().parents[1] / "firmware" / f"EC34-Fn-{VERSION}-A4.pdf"
INK, TEAL, RUST, GRAY, EDGE, MINT, WHITE = map(
    HexColor, ("#12252d", "#00595f", "#8c390f", "#41565c", "#718f92", "#eaf4f2", "#ffffff")
)


def register_fonts(path):
    # Limit the variable font before instancing it. ReportLab embeds the two
    # static TrueType subsets, including the arrows and Chinese characters.
    chars = Path(__file__).read_text(encoding="utf-8") + "".join(map(chr, range(32, 127)))
    font = TTFont(path, recalcTimestamp=False)
    cmap = font.getBestCmap()
    missing = {ch for ch in chars if ch.isprintable() and ord(ch) not in cmap}
    if missing:
        raise ValueError(f"Missing glyphs in {path}: {sorted(missing)}")
    select = subset.Subsetter()
    select.populate(text=chars)
    select.subset(font)
    for name, weight in (("Text", 500), ("Bold", 720)):
        face = instantiateVariableFont(font, {"wght": weight})
        face.recalcTimestamp = False
        face["name"].setName("EC34Print" + name, 6, 3, 1, 1033)
        data = BytesIO()
        face.save(data)
        data.seek(0)
        pdfmetrics.registerFont(PrintFont(name, data))


def text(x, y, value, size=8, color=INK, face="Bold", align="left", width=None):
    if width and pdfmetrics.stringWidth(value, face, size) > width * mm:
        raise ValueError(f"Label too wide: {value}")
    c.setFillColor(color)
    c.setFont(face, size)
    {"left": c.drawString, "mid": c.drawCentredString, "end": c.drawRightString}[align](
        x * mm, -y * mm, value
    )


def line(x, y, right, bottom, color=EDGE, thickness=0.17):
    c.setStrokeColor(color)
    c.setLineWidth(thickness * mm)
    c.line(x * mm, -y * mm, right * mm, -bottom * mm)


def box(x, y, w, h, edge=EDGE, fill=WHITE, radius=1.1, thickness=0.17):
    c.setStrokeColor(edge)
    c.setFillColor(fill)
    c.setLineWidth(thickness * mm)
    c.roundRect(x * mm, -(y + h) * mm, w * mm, h * mm, radius * mm, fill=1)


def side(y, number, title, dimensions, notes):
    text(16, y + 5.8, number, 11, TEAL)
    line(25, y + 1.5, 25, y + 6.2, TEAL, 0.32)
    text(28, y + 5.8, title, 11.7)
    text(16, y + 15, dimensions, 11.2)
    for i, note in enumerate(notes):
        text(16, y + 22.8 + i * 5, note, 8.7, GRAY, "Text", width=53)


def start_label(y, width, height):
    c.saveState()
    c.translate(74 * mm, -y * mm)
    for x, dx in ((0, -1), (width, 1)):
        for z, dz in ((0, -1), (height, 1)):
            line(x + dx * 0.8, z, x + dx * 3.2, z, GRAY)
            line(x, z + dz * 0.8, x, z + dz * 3.2, GRAY)
    c.scale(width / 112, width / 112)
    box(0.5, 0.5, 111, height * 112 / width - 1, INK, WHITE, 1.4, 0.28)


def maintenance(top, strip=False):
    line(3, top, 109, top, INK, 0.32)
    for i, (action, chord, hold, hint) in enumerate((
        ("进刷机盘", "Fn + Enter + . / Del", "2 秒", "接好 USB 线，最后按右下角小数点"),
        ("清蓝牙槽", "Fn + . / Del", "3 秒", "只清当前普通蓝牙槽，松开转 USB"),
    )):
        y = top + (4.9 + 5.9 * i if strip else 5.9 + 7.4 * i)
        text(3.2, y, action, 8.3, RUST if i else TEAL)
        text(19.2, y, chord, 8.6, width=31)
        text(51.2, y, hold, 8.6)
        text(61, y, hint, 7.65, INK, "Text", width=48)
    if not strip:
        line(3, top + 8.1, 109, top + 8.1)


def keypad(y, w, h):
    start_label(y, w, h)
    text(3, 6.8, "EC34", 11.4)
    line(15.2, 3.3, 15.2, 7, TEAL, 0.3)
    text(17.5, 6.8, "Fn 快捷键", 9.4, TEAL)
    text(44.5, 6.8, "按住 Fn，再按对应键", 8.1, INK, "Text")
    text(108.7, 6.8, VERSION, 8.6, align="end")
    line(3, 9.3, 109, 9.3, TEAL, 0.27)
    line(59.3, 11.4, 59.3, 45.6)
    names = ["查模式", "优联", "Bolt", "USB", "蓝牙 1", "蓝牙 2", "蓝牙 3", "电量", "自动", "配对"]
    for n in range(10):
        x = 3 + ((n - 1) % 3) * 18.15 if n else 3
        row = 2 - (n - 1) // 3 if n else 3
        y0 = 11.4 + row * 8.78
        color = RUST if n == 9 else TEAL if n in (0, 1, 2, 3, 7) else INK
        box(x, y0, 17.2 if n else 53.5, 7.9, fill=MINT if n in (1, 2, 3, 4, 5, 6, 7) else WHITE)
        box(x + 1.1, y0 + 1.25, 5.35, 5.35, color, color, 1)
        text(x + 3.8, y0 + 5.2, str(n), 9.3, WHITE, align="mid")
        text(x + 11.65 if n else 15.6, y0 + 5.05, names[n], 7.8, align="mid", width=9.6)
    line(22.1, 39.6, 22.1, 43.7)
    text(24, 42.8, "蓝灯闪数对应模式键号", 7.65, INK, "Text", width=32)
    for i, (arrow, function) in enumerate((("↑", "音量加"), ("↓", "音量减"), ("←", "静音"), ("→", "音量加"))):
        x, y0 = 62 + (i % 2) * 24.4, 11.4 + (i // 2) * 8.78
        box(x, y0, 22.6, 7.9)
        text(x + 4.5, y0 + 5.5, arrow, 11.4, TEAL, align="mid")
        text(x + 9, y0 + 5.1, function, 8.35)
    text(62, 32.7, "电量", 7.9, TEAL)
    text(70, 32.7, "蓝灯闪 1–5 次，每 20% 一档", 7.65, width=39)
    text(62, 38.2, "自动", 7.9, TEAL)
    text(70, 38.2, "USB 与普通蓝牙自动切换", 7.65, INK, "Text", width=39)
    text(62, 43.8, "优联配对", 7.9, RUST)
    text(75, 43.8, "搜索时长按 Fn + 9 满 3 秒", 7.6, width=34)
    maintenance(47.8)
    c.restoreState()


def strip():
    start_label(205, 112, 34)
    text(3, 5.5, "EC34", 10.2)
    text(14, 5.5, VERSION, 8.1, TEAL)
    text(28, 5.5, "按住 Fn", 8.5, TEAL)
    text(44, 5.5, "↑ / →  加音量      ↓  减音量      ←  静音", 8.4, width=65)
    line(3, 7.4, 109, 7.4, TEAL)
    for x, y, n, description in (
        (3, 12.2, "1", "优联"), (19, 12.2, "2", "Bolt"), (35, 12.2, "3", "USB"),
        (51, 12.2, "4 / 5 / 6", "蓝牙 1 / 2 / 3"), (92, 12.2, "8", "自动"),
        (3, 17.5, "0", "查模式"), (24, 17.5, "7", "电量闪 1–5 次，每 20% 一档"),
        (71.5, 17.5, "9", "优联配对，按住 3 秒"),
    ):
        text(x, y, n, 8.3, TEAL)
        text(x + (14.8 if n.startswith("4") else 4.3), y, description, 7.85)
    maintenance(19.6, strip=True)
    c.restoreState()


def sheet():
    c.translate(0, A4[1])
    text(16, 20, "EC34", 23)
    line(44, 13.2, 44, 20.4, TEAL, 0.62)
    text(48.5, 20, "Fn 快捷键背贴", 20)
    text(194, 19.6, f"{VERSION}     /     A4", 11.4, TEAL, align="end")
    line(16, 26.4, 194, 26.4, INK, 0.45)
    text(16, 34, "纵向打印，选择“实际大小”或 100%，关闭“适合页面”。沿四角裁切线剪下任意一张。", 10, INK, "Text")
    text(16, 40, "先用普通纸比对尺寸，再用不干胶纸打印。贴在背面平整处，避开开关、螺丝和脚垫。", 9.2, GRAY, "Text")
    side(53, "01", "标准贴", "112 × 65 mm", ("按住 Fn，轻点小键盘 7。", "数蓝灯闪烁次数，估算电量。"))
    for index, level in enumerate(("0–20%", "21–40%", "41–60%", "61–80%", "81–100%")):
        y = 88.2 + index * 6.1
        for j in range(5):
            c.setFillColor(TEAL if j <= index else MINT)
            c.setStrokeColor(TEAL if j <= index else EDGE)
            c.setLineWidth(0.15 * mm)
            c.circle((17.4 + j * 3.8) * mm, -(y - 1.1) * mm, 1.03 * mm, fill=1)
        text(37, y, f"{index + 1} 次", 8.9, TEAL)
        text(47.5, y, level, 9)
    keypad(53, 112, 65)
    side(135, "02", "小号贴", "90 × 52.2 mm", ("与标准贴内容相同。",))
    text(16, 166, "查看电量时", 8.9, TEAL)
    for i, note in enumerate(("建议打开电池开关，拔下 USB 线。", "若蓝灯持续亮约 1.5 秒，", "表示暂时读不到电量。")):
        text(16, 171.5 + i * 5, note, 8.7, GRAY, "Text", width=53)
    keypad(135, 90, 52.2)
    side(205, "03", "窄条贴", "112 × 34 mm", ("适合横向狭长区域。", "Fn + 0 查当前模式。", "蓝灯闪几下就对应几号模式。"))
    strip()
    line(16, 253, 194, 253)
    text(16, 262, "贴之前先量一下", 10.4, TEAL)
    text(16, 269, "下方两端之间应为 50 mm。", 9.1, face="Text")
    line(16, 279, 66, 279, INK, 0.34)
    for i in range(11):
        line(16 + i * 5, 279, 16 + i * 5, 275 if i % 2 == 0 else 277, INK, 0.25)
    text(16, 284, "0", 7.8)
    text(66, 284, "50 mm", 7.8, align="end")
    text(86, 262, "维护键提醒", 10.4, TEAL)
    for i, note in enumerate((
        "Enter 和 . / Del 均指小键盘上的键，左侧 Del 不参与。",
        "清除前先用 Fn + 4、5 或 6 选槽，再用 Fn + 0 核对。",
        "此操作不可撤销，优联和 Bolt 的绑定不受影响。",
    )):
        text(86, 269 + i * 6, note, 9.1, face="Text")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/NotoSansSC-VF.ttf"))
    parser.add_argument("--out", type=Path, default=DEST)
    args = parser.parse_args()
    register_fonts(args.font)
    c = Canvas(str(args.out), pagesize=A4, invariant=True, pageCompression=1)
    c.setTitle(f"EC34  /  Fn 快捷键背贴  /  {VERSION}")
    c.setAuthor("EC34")
    sheet()
    c.showPage()
    c.save()
