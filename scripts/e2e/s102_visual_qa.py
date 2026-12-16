"""S102 跨格式验收：同源合成样稿 → PDF 与 PPTX 同页序对照、缺陷定位、150 页真实编译。

联测口径（S99 acb5952 / S100 9a42283 / S101 422895b）：
- PDF 走 typesetting.delivery.build_visual_pages + album.render_main_typ/render_page_typ(profile=...)；
- PPTX 走公开适配器 interchange.visual_pptx.write_visual_pptx(pages, out, profile=, asset_root=, mode=)，
  不再经 pages_to_slides 转 pptx_native（保留回落仅当适配器不可用时显式报错，不静默降级）；
- profile：仓内合成 examples/s102-visual/profile.json 为主；--s99-profile 指向 S99 脱敏
  profile.json（TB_VISUAL_TEMPLATE_ROOT 仅 S99 进程级读取，S102 不硬编码本机路径、不读原件）；
- 150 页：真实 Typst 编译 150 页计划并以 PdfReader 页数核对（非字符串渲染列表）。

输出（默认 D:/tenderblueprint/out/visual-s99-s102/S102）：
  visual.pdf / visual.pptx / visual_presentation.pptx / qa-report.json / thumbnails/*.png

检查项（逐项定位到页）：内容/页序、16:9、缺图、越界、遮挡（结构近似）、重复、
图文错配、暗标泄漏（真实路径/文件名/身份字段）、错误注入（页序调换/缺图/越界/实名/重复图号/宽表超列）。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

DEFAULT_OUT = Path("D:/tenderblueprint/out/visual-s99-s102/S102")
EXPECTED_PT = (960.0, 540.0)
_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_PATH_TOKEN_RE = re.compile(r"([A-Za-z]:\\|/[^/\s]+/[^/\s]+/)", re.IGNORECASE)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_profile(profile: dict) -> dict:
    """profile v1 契约核查（S102 侧独立校验，不替代 S100/S101 resolve）：缺项降级标注，非法报错。"""
    errors: list[str] = []
    degraded: list[str] = []
    if not isinstance(profile, dict):
        return {"ok": False, "errors": ["profile 必须为对象"], "degraded": []}
    if profile.get("version") != 1:
        errors.append(f"profile.version 须为 1，实际 {profile.get('version')!r}")
    canvas = profile.get("canvas")
    if not isinstance(canvas, dict):
        errors.append("profile.canvas 缺失")
        degraded.append("canvas")
    else:
        if canvas.get("unit") != "pt":
            errors.append(f"canvas.unit 须为 pt，实际 {canvas.get('unit')!r}")
        for key in ("width", "height"):
            v = canvas.get(key)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
                errors.append(f"canvas.{key} 须为正数 pt，实际 {v!r}")
        if isinstance(canvas.get("width"), (int, float)) and isinstance(canvas.get("height"), (int, float)) and canvas.get("width") and canvas.get("height"):
            ratio = float(canvas["width"]) / float(canvas["height"])
            if abs(ratio - 16 / 9) > 0.02:
                errors.append(f"canvas 非 16:9，宽高比 {ratio:.4f}")
    margin = profile.get("margin")
    if not isinstance(margin, dict):
        degraded.append("margin")
    else:
        for key in ("top", "right", "bottom", "left"):
            v = margin.get(key)
            if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0):
                errors.append(f"margin.{key} 非法: {v!r}")
    colors = profile.get("colors")
    if not isinstance(colors, dict):
        errors.append("profile.colors 缺失")
    else:
        for key in ("primary", "text", "background"):
            v = colors.get(key)
            if v is None:
                degraded.append(f"colors.{key}")
            elif not isinstance(v, str) or not _COLOR_RE.match(v):
                errors.append(f"colors.{key} 须为 #RRGGBB，实际 {v!r}")
    fonts = profile.get("fonts")
    if not isinstance(fonts, dict):
        errors.append("profile.fonts 缺失")
    else:
        for key in ("title", "body"):
            v = fonts.get(key)
            if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
                errors.append(f"fonts.{key} 须为非空字体名数组")
    grid = profile.get("grid")
    if not isinstance(grid, dict):
        degraded.append("grid")
    else:
        cols = grid.get("columns")
        if cols is not None and (not isinstance(cols, int) or isinstance(cols, bool) or cols <= 0):
            errors.append(f"grid.columns 须为正整数，实际 {cols!r}")
        gut = grid.get("gutter")
        if gut is not None and (not isinstance(gut, (int, float)) or gut < 0):
            errors.append(f"grid.gutter 非法: {gut!r}")
    return {"ok": not errors, "errors": errors, "degraded": degraded}


def build_pages(plan: dict) -> list[dict]:
    from tenderblueprint.typesetting.delivery import build_visual_pages

    return build_visual_pages(plan, paper="16:9", toc_per_page=14)


def render_pdf(work: Path, pages: list[dict], example_dir: Path, profile: dict | None = None) -> Path:
    from tenderblueprint.typesetting.album import render_main_typ, render_page_typ

    work.mkdir(parents=True, exist_ok=True)
    (work / "pages").mkdir(parents=True, exist_ok=True)
    tpl = REPO / "templates" / "visual"
    shutil.copyfile(tpl / "base.typ", work / "base.typ")
    shutil.copyfile(tpl / "layouts.typ", work / "layouts.typ")
    shutil.copyfile(tpl / "themes" / "engineering.typ", work / "theme.typ")
    assets = work / "assets"
    assets.mkdir(exist_ok=True)
    for svg in sorted((example_dir / "assets").glob("*.svg")):
        shutil.copyfile(svg, assets / svg.name)
    for page in pages:
        page["file"] = f"{page['page_id']}.typ"
        (work / "pages" / page["file"]).write_text(render_page_typ(page, profile=profile), encoding="utf-8", newline="\n")
    (work / "main.typ").write_text(render_main_typ(pages, profile=profile), encoding="utf-8", newline="\n")
    pdf = work / "visual.pdf"
    proc = subprocess.run(
        ["typst", "compile", str(work / "main.typ"), str(pdf)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Typst 编译失败: {(proc.stderr or '')[:2000]}")
    return pdf


def _png_ref(asset: str) -> str:
    return asset.replace(".svg", ".png") if asset.endswith(".svg") else asset


def render_pptx(pages: list[dict], out: Path, example_dir: Path, profile: dict | None = None, mode: str = "bid") -> dict:
    """S101 公开适配器：同一 list[dict] 页计划直喂，不经 slides 中转。

    python-pptx（经 S101 _fit_picture→add_picture）不能读 SVG；S102 侧把计划
    资产引用映射到同名合成 PNG 再喂适配器（Typst 仍用 SVG 原引用），资产同源不改内容。
    """
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    mapped = copy.deepcopy(pages)
    for page in mapped:
        if page.get("asset"):
            page["asset"] = _png_ref(str(page["asset"]))
        if page.get("assets"):
            page["assets"] = [_png_ref(str(a)) for a in page["assets"]]
    asset_root = example_dir
    return write_visual_pptx(mapped, out, profile=profile, asset_root=asset_root, mode=mode)


def _pdf_pages(pdf: Path) -> tuple[int, list[str], list[tuple[float, float]]]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    texts = [(p.extract_text() or "") for p in reader.pages]
    sizes = [(float(p.mediabox.width), float(p.mediabox.height)) for p in reader.pages]
    return len(reader.pages), texts, sizes


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _pptx_texts(report: dict) -> list[str]:
    out: list[str] = []
    for slide in report.get("slides") or []:
        parts = list(slide.get("texts") or [])
        for table in slide.get("tables") or []:
            for row in table.get("grid") or []:
                parts.extend(str(c) for c in row)
        out.append("\n".join(parts))
    return out


def check_pptx_geometry(pptx_path: Path) -> list[dict]:
    """PPTX 形状几何验收：越界与图片-文本框重叠定位到页（S101 落盘后应清零，断言不弱化）。"""
    from pptx import Presentation
    from pptx.util import Emu

    issues: list[dict] = []
    prs = Presentation(str(pptx_path))
    page_w = float(Emu(prs.slide_width).cm) if prs.slide_width else 0.0
    page_h = float(Emu(prs.slide_height).cm) if prs.slide_height else 0.0
    tol = 0.05
    for idx, slide in enumerate(prs.slides, 1):
        shapes = []
        for shape in slide.shapes:
            try:
                left = float(Emu(shape.left).cm) if shape.left is not None else 0.0
                top = float(Emu(shape.top).cm) if shape.top is not None else 0.0
                width = float(Emu(shape.width).cm) if shape.width else 0.0
                height = float(Emu(shape.height).cm) if shape.height else 0.0
            except Exception:  # noqa: BLE001
                continue
            shapes.append((shape, left, top, width, height))
            if left < -tol or top < -tol or left + width > page_w + tol or top + height > page_h + tol:
                issues.append({
                    "code": "shape_out_of_bounds", "severity": "error", "page": idx,
                    "message": f"PPTX 第{idx}页形状 {shape.shape_type} left={left:.2f} top={top:.2f} w={width:.2f} h={height:.2f}cm，底边 {top + height:.2f}cm 超页高 {page_h:.2f}cm",
                })
        pics = [(s, l, t, w, h) for s, l, t, w, h in shapes if str(s.shape_type) == "PICTURE (13)"]
        texts = [(s, l, t, w, h) for s, l, t, w, h in shapes if str(s.shape_type) != "PICTURE (13)" and getattr(s, "has_text_frame", False) and s.text_frame.text.strip()]
        for _ps, pl, pt, pw_, ph_ in pics:
            for _ts, tl, tt, tw, th in texts:
                ox = max(0.0, min(pl + pw_, tl + tw) - max(pl, tl))
                oy = max(0.0, min(pt + ph_, tt + th) - max(pt, tt))
                if ox > 0.5 and oy > 0.5:
                    issues.append({
                        "code": "shape_overlap", "severity": "error", "page": idx,
                        "message": f"PPTX 第{idx}页图片与文本框重叠 {ox:.2f}×{oy:.2f}cm",
                    })
    return issues


def check_notes_separation(bid_path: Path, pres_path: Path, sentinel: str = "S102_NOTES_SENTINEL") -> dict:
    """述标备注分离负例：bid 无 notes、presentation 有 notes，bid 不得携带哨兵。"""
    from tenderblueprint.interchange.visual_pptx import inspect_visual_pptx

    bid = inspect_visual_pptx(bid_path)
    pres = inspect_visual_pptx(pres_path)
    bid_notes = [s.get("notes_text") or "" for s in bid.get("slides") or []]
    pres_notes = [s.get("notes_text") or "" for s in pres.get("slides") or []]
    bid_blob = bid_path.read_bytes()
    issues: list[dict] = []
    if (bid.get("zip_scan") or {}).get("notes_parts"):
        issues.append({"code": "bid_notes_leak", "severity": "error", "page": None, "message": "bid 模式残留 notesSlide 部件"})
    if any(sentinel in t for t in bid_notes) or sentinel.encode() in bid_blob:
        issues.append({"code": "bid_notes_leak", "severity": "error", "page": None, "message": "bid 模式携带述标哨兵备注"})
    if not any(sentinel in t for t in pres_notes):
        issues.append({"code": "presentation_notes_missing", "severity": "error", "page": None, "message": "presentation 模式未写入述标备注"})
    return {"issues": issues, "ok": not issues, "bid_notes_parts": (bid.get("zip_scan") or {}).get("notes_parts"),
            "pres_notes_parts": (pres.get("zip_scan") or {}).get("notes_parts")}


def check_cross_format(pages: list[dict], pdf: Path, pptx_report: dict, *, bid_mode: str = "bright", tenderer: str = "", pptx_path: Path | None = None) -> dict:
    issues: list[dict] = []

    def add(code: str, page: int | None, message: str, severity: str = "error") -> None:
        issues.append({"code": code, "severity": severity, "page": page, "message": message})

    n_pdf, pdf_texts, pdf_sizes = _pdf_pages(pdf)
    pptx_texts = _pptx_texts(pptx_report)
    n_pptx = int(pptx_report.get("slide_count") or 0)
    n_plan = len(pages)
    if not (n_pdf == n_pptx == n_plan):
        add("page_count_mismatch", None, f"计划 {n_plan} 页 / PDF {n_pdf} 页 / PPTX {n_pptx} 页 不一致")
    if n_plan < 12:
        add("sample_too_short", None, f"同源样稿仅 {n_plan} 页，须 ≥12 页")
    for idx, (w, h) in enumerate(pdf_sizes, 1):
        if abs(w - EXPECTED_PT[0]) > 2 or abs(h - EXPECTED_PT[1]) > 2:
            add("pdf_size_not_16x9", idx, f"PDF 第{idx}页尺寸 {w:.1f}×{h:.1f}pt 非 960×540")
    if not pptx_report.get("is_16x9", True):
        add("pptx_size_not_16x9", None, "PPTX 非 16:9（inspect_visual_pptx.is_16x9=false）")
    expected_titles = [str(p.get("title") or p.get("page_id") or "") for p in pages]
    for i, title in enumerate(expected_titles):
        page_no = i + 1
        norm_title = _norm(title)
        if i < len(pdf_texts) and norm_title and norm_title not in _norm(pdf_texts[i]):
            add("pdf_title_mismatch", page_no, f"PDF 第{page_no}页未找到计划标题: {title}")
        if i < len(pptx_texts) and norm_title and norm_title not in _norm(pptx_texts[i]):
            add("pptx_title_mismatch", page_no, f"PPTX 第{page_no}页未找到计划标题: {title}")
    if n_pptx == n_plan and len(set(_norm(t) for t in pptx_texts)) < n_pptx:
        add("duplicate_pages", None, "PPTX 存在整页重复文本")
    # 暗标：真实路径/文件名/身份字段泄漏（bid 模式）
    for i, page in enumerate(pages, 1):
        blob = " ".join(str(page.get(k) or "") for k in ("title", "caption", "asset", "note", "subtitle"))
        if _PATH_TOKEN_RE.search(blob):
            add("identity_leak", i, "计划页含真实路径形态 token，bid 产物不得携带")
        if bid_mode == "anonymous" and tenderer and tenderer in blob:
            add("identity_leak", i, "暗标页含实名信息")
        if page.get("contains_identity"):
            add("identity_leak", i, "计划页标记含身份信息")
    seen_assets: dict[str, list[int]] = {}
    for i, page in enumerate(pages, 1):
        assets: list[str] = []
        if page.get("asset"):
            assets.append(str(page["asset"]))
        assets += [str(a) for a in (page.get("assets") or [])]
        for a in assets:
            seen_assets.setdefault(a, []).append(i)
        missing = [str(x) for x in (page.get("missing_assets") or [])]
        for m in missing:
            add("missing_figure", i, f"计划页缺图清单: {m}（合成样稿应为 0，出现即定位）", "warning")
        if page.get("kind") == "site_plan" and not page.get("asset") and not missing:
            add("missing_figure", i, "site_plan 页无图且无缺图清单")
    for asset, pnos in seen_assets.items():
        if len(pnos) > 1:
            add("duplicate_figure", pnos[0], f"同一资产 {asset} 重复引用页 {pnos}", "warning")
    for idx, slide in enumerate(pptx_report.get("slides") or [], 1):
        for table in slide.get("tables") or []:
            cols = table.get("cols") or 0
            if cols > 12:
                add("table_too_wide", idx, f"PPTX 第{idx}页表格 {cols} 列超限")
        if slide.get("image_count", 0) > 4:
            add("image_overcrowd", idx, f"PPTX 第{idx}页图片 {slide['image_count']} 张疑似遮挡")
        if not slide.get("shapes_in_bounds", True):
            add("shape_out_of_bounds", idx, f"PPTX 第{idx}页 inspect shapes_in_bounds=false")
    pdf_blobs = [_norm(t) for t in pdf_texts]
    if len(set(pdf_blobs)) < len(pdf_blobs):
        add("duplicate_pages", None, "PDF 存在整页重复文本")
    if pptx_path is not None and Path(pptx_path).exists():
        for issue in check_pptx_geometry(Path(pptx_path)):
            issues.append(issue)
    return {"issues": issues, "ok": not any(i["severity"] == "error" for i in issues),
            "pdf_pages": n_pdf, "pptx_pages": n_pptx, "plan_pages": n_plan}


def injection_checks(plan: dict, pages: list[dict], pdf: Path | None = None, pptx_report: dict | None = None, pptx_path: Path | None = None) -> dict:
    """错误注入：逐项应被上层校验/PDF-PPTX 对照定位到页（内存副本，不改源计划）。"""
    from tenderblueprint.typesetting.delivery import validate_bound_plan

    results: list[dict] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append({"name": name, "detected": ok, "detail": detail})

    swapped = copy.deepcopy(pages)
    if len(swapped) >= 3:
        swapped[1], swapped[2] = swapped[2], swapped[1]
    if pdf is not None and pptx_report is not None:
        cross_swapped = check_cross_format(swapped, pdf, pptx_report, pptx_path=pptx_path)
        bad_pages = sorted({i["page"] for i in cross_swapped["issues"] if i["page"] is not None and "title_mismatch" in i["code"]})
        record("page_order_swap", bool(bad_pages), f"真调换第2/3页后 title_mismatch 落页 {bad_pages}，issues={len(cross_swapped['issues'])}")
    else:
        record("page_order_swap", swapped != pages, "内存调换第2/3页后页序与计划不一致")

    bad = copy.deepcopy(plan)
    bad["figures"] = [dict(bad["figures"][0], asset="", required=True), dict(bad["figures"][0], figure_id="FX", number="图3-1")]
    codes = {e["code"] for e in validate_bound_plan(bad)["errors"]}
    record("missing_and_duplicate_figure", "figure_missing_asset" in codes and "figure_number_duplicate" in codes,
           f"validate_bound_plan codes={sorted(codes)}")

    bad2 = copy.deepcopy(plan)
    bad2["bid_mode"] = "anonymous"
    bad2["tenderer"] = "合成测试人名"
    bad2["figures"] = [dict(bad2["figures"][0], caption="含合成测试人名水印", embedded_text="合成测试人名")]
    codes2 = {e["code"] for e in validate_bound_plan(bad2)["errors"]}
    record("identity_leak", "figure_identity_leak" in codes2, f"codes={sorted(codes2)}")

    bad3 = copy.deepcopy(plan)
    bad3["schedule"] = [{"label": "越界合成行", "start": 85, "duration": 20}]
    codes3 = {e["code"] for e in validate_bound_plan(bad3)["errors"]}
    record("schedule_out_of_range", "schedule_out_of_range" in codes3, f"codes={sorted(codes3)}")

    bad_profile = {"version": 2, "canvas": {"unit": "cm", "width": 960, "height": 720}, "colors": {"primary": "red", "text": "#1A1A1A", "background": "#FFFFFF"}}
    pv = validate_profile(bad_profile)
    record("profile_illegal", not pv["ok"], f"errors={pv['errors']}")

    # 宽表超列注入：S101 write_visual_pptx 应显式拒绝（或 S102 对照检出定位）
    wide_pages = copy.deepcopy(pages)
    for p in wide_pages:
        if p.get("kind") == "equipment_material":
            p["header"] = [f"列{i}" for i in range(20)]
            p["rows"] = [[f"值{i}" for i in range(20)]]
            break
    wide_detected = False
    wide_detail = ""
    try:
        from tenderblueprint.interchange.visual_pptx import write_visual_pptx
        import tempfile
        with tempfile.TemporaryDirectory(prefix="s102-wide-") as td:
            write_visual_pptx(wide_pages, Path(td) / "wide.pptx", profile=None, asset_root=None, mode="bid")
        wide_detail = "宽表未被拒绝（静默产出）"
    except Exception as exc:  # noqa: BLE001
        wide_detected = True
        wide_detail = f"{type(exc).__name__}: {exc}"[:300]
    record("wide_table_rejected", wide_detected, wide_detail)
    return {"checks": results, "ok": all(r["detected"] for r in results)}


def make_thumbnails(pdf: Path, out_dir: Path, max_pages: int = 20) -> list[str]:
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf))
    made: list[str] = []
    for i in range(min(len(doc), max_pages)):
        page = doc[i]
        bitmap = page.render(scale=0.5)
        pil = bitmap.to_pil()
        path = out_dir / f"page-{i + 1:03d}.png"
        pil.save(str(path))
        made.append(str(path))
    return made


def run_stress_150(out_dir: Path, example_dir: Path, profile: dict | None = None) -> dict:
    """150 页低负载单实例真实编译：构造 150 页同源计划，Typst 编译后以 PdfReader 核页数。

    口径：整本编译页数检查（typst compile + PDF 页数），非字符串渲染列表。
    串行单实例，不启多进程；失败显式报错并保留 stderr 摘要。
    """
    import time

    plan = _load_json(example_dir / "plan.json")
    base = build_pages(plan)
    pages150: list[dict] = []
    for i in range(150):
        src = copy.deepcopy(base[i % len(base)])
        src["page_id"] = f"stress-{i + 1:03d}"
        src["title"] = f"压力页{i + 1:03d}-{src.get('title') or ''}"
        if src.get("kind") == "toc":
            src["toc_entries"] = [(src["title"], src["page_id"])]
        pages150.append(src)
    work = out_dir / "stress150-work"
    t0 = time.perf_counter()
    try:
        pdf = render_pdf(work, pages150, example_dir, profile=profile)
        from pypdf import PdfReader
        actual = len(PdfReader(str(pdf)).pages)
        elapsed = time.perf_counter() - t0
        return {"pages": len(pages150), "pdf_pages": actual, "errors": [],
                "elapsed_s": round(elapsed, 3), "mode": "serial_low_load_single_instance_real_compile",
                "ok": actual == 150}
    except Exception as exc:  # noqa: BLE001
        elapsed = time.perf_counter() - t0
        return {"pages": len(pages150), "pdf_pages": None, "errors": [f"{type(exc).__name__}: {exc}"[:500]],
                "elapsed_s": round(elapsed, 3), "mode": "serial_low_load_single_instance_real_compile",
                "ok": False}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S102 跨格式验收")
    ap.add_argument("--example-dir", default=str(REPO / "examples" / "s102-visual"))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--s99-profile", default=None, help="S99 脱敏 profile.json 路径（可选，缺省用仓内合成 profile）")
    ap.add_argument("--stress", action="store_true", help="附带 150 页真实编译压测")
    args = ap.parse_args(argv)
    example_dir = Path(args.example_dir)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    plan = _load_json(example_dir / "plan.json")
    profile_path = Path(args.s99_profile) if args.s99_profile else (example_dir / "profile.json")
    profile = _load_json(profile_path)
    pv = validate_profile(profile)
    pages = build_pages(plan)
    # 述标哨兵备注只进 presentation 对照页，不进主样稿 bid 产物
    pres_pages = copy.deepcopy(pages)
    for p in pres_pages:
        if p.get("kind") == "section":
            p["notes"] = "述标说明 S102_NOTES_SENTINEL（合成）"
            break
    pdf = render_pdf(out / "typst-work", pages, example_dir, profile=profile)
    shutil.copyfile(pdf, out / "visual.pdf")
    pptx_report = render_pptx(pages, out / "visual.pptx", example_dir, profile=profile, mode="bid")
    pres_report = render_pptx(pres_pages, out / "visual_presentation.pptx", example_dir, profile=profile, mode="presentation")
    cross = check_cross_format(pages, out / "visual.pdf", pptx_report,
                                 bid_mode=str(plan.get("bid_mode") or "bright"),
                                 tenderer=str(plan.get("tenderer") or ""),
                                 pptx_path=out / "visual.pptx")
    notes_sep = check_notes_separation(out / "visual.pptx", out / "visual_presentation.pptx")
    inj = injection_checks(plan, pages, out / "visual.pdf", pptx_report, out / "visual.pptx")
    thumbs = make_thumbnails(out / "visual.pdf", out / "thumbnails")
    stress = run_stress_150(out, example_dir, profile=profile) if args.stress else {"skipped": True}
    ok_all = cross["ok"] and pv["ok"] and inj["ok"] and notes_sep["ok"] and (stress.get("ok", True) if args.stress else True)
    report = {
        "schema": "s102-visual-qa/2",
        "integrated": {"s99": "acb5952", "s100": "9a42283", "s101": "422895b"},
        "profile_source": str(profile_path),
        "plan_pages": cross["plan_pages"], "pdf_pages": cross["pdf_pages"], "pptx_pages": cross["pptx_pages"],
        "profile": pv, "cross_format": cross, "injection": inj, "notes_separation": notes_sep,
        "thumbnails": thumbs, "stress150": stress,
        "manual_signoff": {"status": "pending", "note": "人工逐页视觉签认未做，机器预筛不替代人工"},
        "pdf_sha256": hashlib.sha256((out / "visual.pdf").read_bytes()).hexdigest(),
        "pptx_sha256": hashlib.sha256((out / "visual.pptx").read_bytes()).hexdigest(),
    }
    (out / "qa-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(json.dumps({"ok": ok_all, "plan_pages": len(pages),
                      "pdf_pages": cross["pdf_pages"], "pptx_pages": cross["pptx_pages"],
                      "issues": cross["issues"][:20], "profile_ok": pv["ok"], "injection_ok": inj["ok"],
                      "notes_ok": notes_sep["ok"], "thumbnails": len(thumbs), "stress": stress}, ensure_ascii=False))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
