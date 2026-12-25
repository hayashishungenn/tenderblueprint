import math
from html import escape

from .site_models import require

COLORS = {"TIE": "#b44720", "WATER": "#0875ae", "CURVE": "#006d77", "SOIL": "#9a7046",
          "POST": "#16517b", "BEAM": "#b44720", "STRUT": "#b44720", "AXIS": "#899baa"}


def draw(sheet, code, run, root, warning):
    import ezdxf
    from ezdxf import units

    doc = ezdxf.new("R2010", setup=True, units=units.MM)
    doc.styles.new("CN", dxfattribs={"font": "msyh.ttc"})
    model = doc.modelspace()
    doc.appids.add("TB_MEMBER")
    xs, ys = [], []
    has_frame = any(row[0] in {"FRAME", "SLAB"} for row in sheet.lines)
    for layer, x, y, u, v, member in sheet.lines:
        if layer != "MARK" and not (layer == "TIE" and has_frame):
            xs.extend([x, u])
            ys.extend([y, v])
        if layer not in doc.layers:
            doc.layers.add(layer, color=1 + len(doc.layers) % 6)
        entity = model.add_line((1000*x, 1000*y), (1000*u, 1000*v), dxfattribs={"layer": layer})
        entity.set_xdata("TB_MEMBER", [(1000, member), (1000, code), (1000, run)])
    left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
    w, h = right-left, top-bottom
    require(math.isfinite(w+h) and max(w, h) > 0, "图形范围非法")
    scale = min(940/(w or 1), 735/(h or 1))
    ox, oy = 590-scale*(left+right)/2, 520+scale*(top+bottom)/2

    def line(x, y, u, v, color="#697f92", pen=1):
        svg.append(f'<path d="M{x:.4f} {y:.4f} L{u:.4f} {v:.4f}" stroke="{color}" stroke-width="{pen}" />')

    def label(x, y, value, size=20, color="#18334a"):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}">{escape(str(value))}</text>')

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1584" height="1120" viewBox="0 0 1584 1120">',
           '<rect width="1584" height="1120" fill="white"/>',
           '<rect x="26" y="26" width="1532" height="1068" stroke="#18334a" fill="none" stroke-width="2"/>',
           '<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif">']
    label(62, 88, sheet.title, 34)
    label(1160, 84, code, 26)
    line(26, 119, 1558, 119)
    line(1145, 119, 1145, 1000)
    line(26, 1000, 1558, 1000)
    label(1170, 180, "图示参数", 24)
    for i, note in enumerate(sheet.notes):
        label(1170, 230+46*i, note, min(19, 355/max(1, len(note))))
    label(1170, 860, "试算草图 · 品茗实测待核", 20, "#a63818")
    label(1170, 904, "仅供复核，禁止用于施工", 20, "#a63818")
    label(1170, 948, warning, 20, "#a63818")
    label(55, 1058, f"施工安全计算     /     {code}     /     {run}", 19)
    label(1120, 1058, "尺寸 mm    ·    按标注读数", 19)
    for layer, x, y, u, v, member in sheet.lines:
        svg.append(f'<g data-member="{escape(member)}">')
        line(ox+scale*x, oy-scale*y, ox+scale*u, oy-scale*v, COLORS.get(layer, "#233f58"), 2.8)
        svg.append("</g>")
    doc.layers.add("NOTES")
    doc.layers.add("DIMS")
    for i, note in enumerate([code+" "+sheet.title, run, "品茗待核 / 禁止用于施工 / "+warning, *sheet.notes]):
        model.add_text(note, height=17000/scale, dxfattribs={"style": "CN", "layer": "NOTES"}).set_placement(
            (1000*left, 1000*top + (110000+36000*i)/scale))
    for vertical, extent in enumerate([w, h]):
        if any(row[0] == "AXIS" for row in sheet.lines) and not vertical:
            continue
        if extent == 0:
            continue
        x0, y0 = ox+scale*left, oy-scale*bottom
        if vertical:
            line(72, y0, 72, y0-h*scale)
            for y in (y0, y0-h*scale):
                line(62, y, x0, y)
            svg.append('<g transform="translate(60,565) rotate(-90)">')
            label(0, 0, f"{h*1000:.3f}", 18)
            svg.append("</g>")
        else:
            line(x0, 939, x0+w*scale, 939)
            for x in (x0, x0+w*scale):
                line(x, y0, x, 949)
            label(530, 969, f"{w*1000:.3f}", 18)
        dim = model.add_linear_dim(
            base=(1000*left-50000/scale, 1000*bottom-50000/scale),
            p1=(1000*left, 1000*bottom),
            p2=(1000*(left if vertical else right), 1000*(top if vertical else bottom)),
            angle=90 if vertical else 0, dxfattribs={"layer": "DIMS"},
            override={"dimtxt": 16000/scale, "dimasz": 9000/scale, "dimdec": 3})
        dim.render()
    svg.append("</g></svg>")
    (root/f"{code}.svg").write_text("\n".join(svg), encoding="utf-8")
    path = root/f"{code}.dxf"
    doc.saveas(path)
    readback = ezdxf.readfile(path)
    require(readback.units == units.MM and not readback.audit().errors, "DXF 读回失败")
    lines = list(readback.modelspace().query("LINE"))
    require(len(lines) == len(sheet.lines), "DXF 构件数不一致")
    for item, expected in zip(lines, sheet.lines):
        require([tag.value for tag in item.get_xdata("TB_MEMBER")] == [expected[-1], code, run], "DXF 构件标识不一致")
        actual = [item.dxf.start.x, item.dxf.start.y, item.dxf.end.x, item.dxf.end.y]
        require(item.dxf.layer == expected[0] and all(
            math.isclose(a, b*1000, abs_tol=1e-7) for a, b in zip(actual, expected[1:5])), "DXF 几何不一致")
