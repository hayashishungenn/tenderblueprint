"""等刚度连续梁，铰支端、无沉降，各跨均布。支点弯矩下缘受拉为正。"""
import math


def continuous(xs, q):
    import numpy as np

    spans = [b-a for a, b in zip(xs, xs[1:])]
    if not spans or min(spans) < 1e-5:
        raise ValueError("支点须严格递增且间距至少 0.01 mm")
    # 三弯矩方程的右端为相邻简支弯矩图的一次矩。
    size = len(spans)-1
    matrix = np.zeros((size, size))
    rhs = []
    for i, (a, b) in enumerate(zip(spans, spans[1:])):
        matrix[i, i] = 2*(a+b)
        if i:
            matrix[i, i-1] = matrix[i-1, i] = a
        rhs.append(-q*(a**3+b**3)/4)
    moments = [0., *(np.linalg.solve(matrix, rhs).tolist() if size else []), 0.]
    loads = [0.]*len(xs)
    peak = max(map(abs, moments))
    for i, length in enumerate(spans):
        left = q*length/2 + (moments[i+1]-moments[i])/length
        loads[i] += left
        loads[i+1] += q*length-left
        if 0 < left < q*length:
            peak = max(peak, abs(moments[i]+left**2/(2*q)))
    expected = q*(xs[-1]-xs[0])
    if not (math.isclose(sum(loads), expected, abs_tol=1e-9)
            and math.isclose(sum(x*f for x, f in zip(xs, loads)), expected*(xs[-1]+xs[0])/2, abs_tol=1e-9)):
        raise ValueError("连续梁反力平衡失败")
    return loads, moments, peak


def transfer(p, shared, beam, span, bays, width, line, q):
    from .base import positive
    xs = [i*span for i in range(bays+1)]
    offsets = p.get("extra_posts_m", [] if shared or not beam else [width/2])
    if not isinstance(offsets, list) or len(offsets) > 12:
        raise ValueError("extra_posts_m 须为至多 12 项的横向偏距")
    inner = [positive({"offset": v}, "offset") for v in offsets]
    rows = [0., *inner, width]
    # 纵向单位线荷载的反力系数乘以面压或梁线载，得到每道横梁的实际荷载。
    trib, longitudinal, peak = continuous(xs, 1.)
    slab_rows = rows if shared or not beam else [0., width]
    reactions, moments, cross = continuous(slab_rows, q)
    unit = [0.]*len(rows)
    for y, force in zip(slab_rows, reactions):
        unit[rows.index(y)] += force
    if beam:
        if shared and not inner:
            unit = [v+line/2 for v in unit]
            cross += line*width/4
        elif width/2 in inner:
            unit[rows.index(width/2)] += line
        elif not shared and len(inner) == 2 and inner[0] < width/2 < inner[1]:
            a, b = width/2-inner[0], inner[1]-width/2
            unit[1] += line*b/(a+b)
            unit[2] += line*a/(a+b)
            cross = max(cross, line*a*b/(a+b))
        else:
            raise ValueError("梁底须设中心支点，分柱也可用跨越中心的两根独立支柱")
        if not shared and (len(inner) > 2 or (len(inner) == 2 and width/2 in inner)):
            raise ValueError("分柱仅支持单根居中或两柱分担")
    if any(b-a < 1e-5 for a,b in zip(rows, rows[1:])) or min(unit) < 0:
        raise ValueError("支点越界、重叠或出现上拔反力")
    loads = {f"P{i+1}-{j+1}": t*r for i,t in enumerate(trib) for j,r in enumerate(unit)}
    return rows, loads, {
        "row_offsets_m": rows, "longitudinal_tributary_m": trib,
        "longitudinal_unit_moments": longitudinal, "cross_moments_kNm": [v*max(trib) for v in moments],
        "longitudinal_peak_kNm": peak*(q*width+line), "cross_peak_kNm": cross*max(trib),
    }
