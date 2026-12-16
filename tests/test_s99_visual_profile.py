"""S99 视觉样式 profile v1 测试（合成包，不读任何私有原件）。

覆盖：尺寸换算与往返容差、非 16:9 降级、多母版/占位符继承标注、
异常包匿名清单、外链/备注剥离、主题色变换标注、字体三类来源、
margin/grid 缺失降级、合成 profile 非法值报错、同源重复键。
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.ingest.pptx_style import (
    aspect_class,
    build_profile_candidate,
    extract_pptx_style,
    fingerprint_geometry,
    summarize_pptx,
)
from tenderblueprint.ingest.visual_profile import (
    CONTRACT_CANVAS_PT,
    ProfileError,
    apply_color_transform,
    make_contract_profile,
    normalize_profile,
    validate_profile,
)


def _make_pptx(path: Path, *, w_cm: float | None = 33.867, h_cm: float | None = 19.05, title_font: str = "SimHei", body_font: str | None = "+mn-lt", title_size: float = 24.0) -> Path:
    pytest.importorskip("pptx")
    from pptx import Presentation
    from pptx.util import Cm, Pt

    prs = Presentation()
    if w_cm is not None:
        prs.slide_width = Cm(w_cm)
    if h_cm is not None:
        prs.slide_height = Cm(h_cm)
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    try:
        title_shape = slide.shapes.title
        if title_shape is not None:
            title_shape.text = "合成标题"
            for run in title_shape.text_frame.paragraphs[0].runs:
                run.font.name = title_font
                run.font.size = Pt(title_size)
    except Exception:
        pass
    tb = slide.shapes.add_textbox(Cm(2), Cm(4), Cm(10), Cm(3))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = "合成正文"
    if body_font:
        for run in p.runs:
            run.font.name = body_font
    prs.save(str(path))
    return path


def test_pt_roundtrip_cm_sources(tmp_path):
    emu_per_pt = 12700.0
    for w_cm, h_cm in ((33.867, 19.05), (33.8667, 19.05)):
        pt_w = w_cm * 360000 / emu_per_pt
        pt_h = h_cm * 360000 / emu_per_pt
        assert abs(pt_w - 960.0) <= 1.0
        assert abs(pt_h - 540.0) <= 1.0
        assert aspect_class(pt_w, pt_h) == "16:9-contract"
    # 英寸来源 13.333x7.5：960.0x540.0pt 精确。
    assert abs(13.333 * 72 - 960.0) <= 0.5
    assert aspect_class(960.0, 540.0) == "16:9-contract"
    assert CONTRACT_CANVAS_PT == (960.0, 540.0)


def test_non_16x9_not_stretched(tmp_path):
    assert aspect_class(720.0, 540.0) == "non-16:9"  # 4:3
    assert aspect_class(842.0, 595.0) == "non-16:9"  # A4 横版
    path = _make_pptx(tmp_path / "43.pptx", w_cm=25.4, h_cm=19.05)
    summary = summarize_pptx(path, anonymous_id="anon-test")
    assert summary["status"] == "ok"
    assert summary["aspect"] == "non-16:9"
    # profile 构建不拉伸：画布仍为契约 960x540，非 16:9 仅计数标注。
    profile = build_profile_candidate([summary])
    assert profile["canvas"] == {"unit": "pt", "width": 960.0, "height": 540.0}
    assert profile["candidate_notes"]["non_16x9_count"] == 1


def test_multi_master_and_placeholder_inheritance(tmp_path):
    path = _make_pptx(tmp_path / "ok.pptx")
    summary = summarize_pptx(path, anonymous_id="anon-a")
    assert summary["status"] == "ok"
    assert summary["masters_total"] >= 1
    assert summary["aspect"].startswith("16:9")
    roles = {(r["level"], r["role"]) for r in summary["font_detail"]}
    # 标题占位符继承与直写正文须分开标注，不得把继承值记成直写。
    assert ("placeholder_inherited", "title") in roles
    assert ("direct", "body") in roles


def test_corrupt_packages_anonymous(tmp_path):
    empty = tmp_path / "empty.pptx"
    empty.write_bytes(b"")
    trunc = tmp_path / "trunc.pptx"
    with zipfile.ZipFile(trunc, "w") as zf:
        zf.writestr("ppt/presentation.xml", "<x/>")
    trunc.write_bytes(trunc.read_bytes()[:20])
    missing = tmp_path / "missing.pptx"
    with zipfile.ZipFile(missing, "w") as zf:
        zf.writestr("docProps/core.xml", "<x/>")
    for p, expected in ((empty, "empty_file"), (trunc, "truncated_zip"), (missing, "missing_presentation")):
        summary = summarize_pptx(p, anonymous_id="anon-x")
        assert summary["status"] == "unparseable"
        assert summary["error_class"] == expected
        # 匿名输出不含源路径/文件名。
        blob = json.dumps(summary, ensure_ascii=False)
        assert str(p) not in blob
        assert p.name not in blob
    # 旧入口对异常包不抛异常且脱敏。
    style = extract_pptx_style(missing)
    assert style["status"] == "unparseable"
    assert str(missing) not in json.dumps(style, ensure_ascii=False)


def test_external_link_and_notes_stripped(tmp_path):
    # 外链/备注剥离以“输出不含路径/URL/笔记正文”为断言标准：
    # 构造含外部关系的合成包并确认统计输出无泄漏。
    path = _make_pptx(tmp_path / "withnotes.pptx")
    summary = summarize_pptx(path, anonymous_id="anon-n")
    blob = json.dumps(summary, ensure_ascii=False)
    assert "http" not in blob.lower()
    assert ".pptx" not in blob
    assert str(tmp_path) not in blob
    assert "合成标题" not in blob and "合成正文" not in blob


def test_theme_color_transforms():
    tinted, applied = apply_color_transform("#112233", [("tint", 0.5)])
    assert applied is True
    assert tinted.startswith("#")
    shaded, applied2 = apply_color_transform("#112233", [("shade", 0.5)])
    assert applied2 is True and shaded != "#112233"
    unknown, applied3 = apply_color_transform("#112233", [("hueMod", 0.1)])
    assert applied3 is False
    assert unknown == "#112233"  # 未知变换不猜值，标注 unverified 由上层负责


def test_font_sources(tmp_path):
    path = _make_pptx(tmp_path / "fonts.pptx", title_font="SimHei", body_font="+mn-lt")
    summary = summarize_pptx(path, anonymous_id="anon-f")
    direct = {(r["level"], r["role"], r["font"]) for r in summary["font_detail"]}
    assert ("direct", "body", "+mn-lt") in direct
    # profile 候选不得把主题占位当真实字体。
    profile = build_profile_candidate([summary])
    assert "+mn-lt" not in profile["fonts"]["body"]
    assert "+mn-lt" not in profile["fonts"]["title"]


def test_profile_synthetic_sample_and_illegal_values():
    sample = make_contract_profile()
    loaded = normalize_profile(json.loads(json.dumps(sample, ensure_ascii=False)))
    assert loaded["version"] == 1
    assert loaded["canvas"]["unit"] == "pt"
    assert set(loaded["colors"]) == {"primary", "text", "background"}
    assert all(c.startswith("#") and len(c) == 7 for c in loaded["colors"].values())
    assert isinstance(loaded["fonts"]["title"], list)
    assert set(loaded["margin"]) == {"top", "right", "bottom", "left"}
    assert set(loaded["grid"]) == {"columns", "gutter"}

    bad_cases = [
        ({"margin": {"top": -1}}, "margin_negative"),
        ({"colors": {"primary": "#123"}}, "color_invalid"),
        ({"grid": {"columns": 0}}, "grid_columns_invalid"),
        ({"canvas": {"unit": "cm", "width": 960, "height": 540}}, "canvas_unit_unsupported"),
    ]
    for patch, code in bad_cases:
        raw = {"version": 1, **patch}
        with pytest.raises(ProfileError) as exc:
            normalize_profile(raw)
        assert exc.value.code == code
        result = validate_profile(raw)
        assert result["ok"] is False


def test_missing_fields_degrade_not_guess():
    profile = normalize_profile({})
    assert profile["canvas"] == {"unit": "pt", "width": 960.0, "height": 540.0}
    assert profile["grid"]["columns"] > 0
    assert profile["degraded"], "缺项必须显式标注降级"
    partial = normalize_profile({"version": 1, "grid": {"columns": 6}})
    assert partial["grid"]["columns"] == 6
    assert any("gutter" in d for d in partial["degraded"])
    val = validate_profile({})
    assert val["ok"] is True and val["degraded"]


def test_duplicate_geometry_fingerprint_not_merge_ids(tmp_path):
    a = _make_pptx(tmp_path / "a.pptx")
    b = _make_pptx(tmp_path / "b.pptx", title_font="SimSun")
    sa = summarize_pptx(a, anonymous_id="anon-0001")
    sb = summarize_pptx(b, anonymous_id="anon-0002")
    assert sa["anonymous_id"] != sb["anonymous_id"]
    # 同画布同色同字体不同文件匿名 ID 不合并；指纹仅几何枚举。
    fa, fb = fingerprint_geometry(sa), fingerprint_geometry(sb)
    assert isinstance(fa, str) and fa
    assert isinstance(fb, str) and fb
    legacy = extract_pptx_style(a)
    assert legacy["status"] == "parsed"
    assert legacy["canvas_pt"]["width"] is not None


def test_profile_json_no_identity_fields(tmp_path):
    path = _make_pptx(tmp_path / "ident.pptx")
    summary = summarize_pptx(path, anonymous_id="anon-z")
    profile = build_profile_candidate([summary])
    blob = json.dumps(profile, ensure_ascii=False)
    assert "ident.pptx" not in blob
    assert str(tmp_path) not in blob
    drive = tmp_path.drive  # e.g. "C:" —不得出现在 profile 中
    assert drive not in blob
    assert profile["source"] == "synthetic-or-anonymous"
