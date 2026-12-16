"""一次性生成 S102 合成 PNG 资产（PPTX 图片对象用，Typst 仍用 SVG）。"""
from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[2] / "examples" / "s102-visual" / "assets"
specs = [
    ("node.png", (18, 48, 74), "基础节点合成示意"),
    ("node2.png", (42, 90, 58), "梁柱节点合成示意"),
    ("site.png", (120, 130, 145), "总平面合成示意 无比例"),
]
for name, color, text in specs:
    img = Image.new("RGB", (400, 180), color)
    d = ImageDraw.Draw(img)
    d.rectangle([10, 10, 390, 170], outline="white", width=2)
    d.text((20, 80), text, fill="white")
    img.save(root / name)
    print(root / name)
