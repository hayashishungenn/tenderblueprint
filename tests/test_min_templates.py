"""S22c 最小可复制 Typst 工程测试：仓外复制编译、PDF 结构与路径自包含。

两个示例（examples/template-document-min、examples/template-visual-min）
复制到仓库外临时目录后，只执行 `typst compile main.typ`：
- 文档型断言 A4 尺寸、页数下限、目录页码与关键中文文本可检索；
- 图册型断言 16:9 尺寸、精确页数与目录自动页码与实际页一致；
- 两套示例的 .typ 引用只允许指向示例目录内的相对路径；
- 示例内的模板副本须与 templates/ 下对应文件逐字一致（防副本漂移）。

系统无 typst 时按既有惯例 skip 并写明原因，不伪造通过。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOC_EXAMPLE = REPO_ROOT / "examples" / "template-document-min"
VIS_EXAMPLE = REPO_ROOT / "examples" / "template-visual-min"

DOC_BODY_FONTS = ("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif")
DOC_HEADING_FONTS = ("SimHei", "Noto Sans SC", "Source Han Sans", "DejaVu Sans")
VIS_FONTS = ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run(
            [exe, "fonts"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except Exception:
        return ""
    return proc.stdout or "" if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()


def _any_font(families: tuple[str, ...]) -> bool:
    return any(family in _FONT_OUTPUT for family in families)


# 文档型示例优先 SimSun；既有测试（test_document_build.NEEDS_SIMSUN_SIMHEI）
# 已记录 GitHub Windows runner 上 SimSun 字形/ToUnicode 不完整、文本抽取为 NUL，
# 故该环境同样显式 skip（断言标题与正文文本的用例），不静默放行。
NEEDS_TYPST_DOC = pytest.mark.skipif(
    shutil.which("typst") is None
    or not (_any_font(DOC_BODY_FONTS) and _any_font(DOC_HEADING_FONTS))
    or (sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"),
    reason="需要 typst 与至少一组可回退的中文字体（GitHub Windows runner 的 SimSun 字形不完整，见 test_document_build）",
)
NEEDS_TYPST_VIS = pytest.mark.skipif(
    shutil.which("typst") is None or not _any_font(VIS_FONTS),
    reason="需要 typst 与至少一款回退字体（Source Han Sans/Noto Sans SC/SimHei/DejaVu Sans）",
)


def _copy_example(tmp_path: Path, source: Path, name: str) -> Path:
    dest = tmp_path / name
    shutil.copytree(source, dest)
    return dest


def _compile_example(workdir: Path) -> Path:
    exe = shutil.which("typst")
    assert exe is not None  # 由 NEEDS_TYPST_* 前置条件保证
    proc = subprocess.run(
        [exe, "compile", "main.typ"],
        cwd=workdir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    assert proc.returncode == 0, (
        f"typst compile 在仓外复制件上失败（exit {proc.returncode}）:\n"
        f"{(proc.stderr or '')[:2000]}"
    )
    pdf = workdir / "main.pdf"
    assert pdf.is_file(), "typst compile 未生成 main.pdf"
    return pdf


def _page_texts(pdf: Path) -> list[str]:
    from pypdf import PdfReader

    return [(page.extract_text() or "") for page in PdfReader(str(pdf)).pages]


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _line_ending_with(page_text: str, needle: str, ending: str) -> bool:
    """目录行断言：同一物理行含标题且以期望页码收尾。"""
    pattern = re.compile(rf"[^\n]*{re.escape(needle)}[^\n]*{re.escape(ending)}\s*$", re.M)
    return pattern.search(page_text) is not None


# ---------------------------------------------------------------------------
# 路径自包含与副本一致性（不依赖 typst，任何环境都执行）
# ---------------------------------------------------------------------------

_REF_RE = re.compile(r'(?:import|include|image|json)\s*\(\s*"([^"]+)"|(?:import|include)\s+"([^"]+)"')


def _example_refs(example: Path) -> list[tuple[Path, str]]:
    refs: list[tuple[Path, str]] = []
    for typ in sorted(example.rglob("*.typ")):
        for line in typ.read_text(encoding="utf-8").splitlines():
            # 跳过行注释：模板注释里写有页面 import 的示意文字，不是真实引用。
            code = line.split("//", 1)[0]
            for match in _REF_RE.finditer(code):
                target = match.group(1) or match.group(2)
                refs.append((typ, target))
    return refs


@pytest.mark.parametrize("example", [DOC_EXAMPLE, VIS_EXAMPLE], ids=["document", "visual"])
def test_min_example_refs_stay_inside_example(example: Path) -> None:
    assert (example / "main.typ").is_file()
    assert (example / "README.md").is_file()
    refs = _example_refs(example)
    assert refs, f"{example} 未发现任何相对引用，扫描方式可能失效"
    root = example.resolve()
    for source, target in refs:
        posix = PurePosixPath(target.replace("\\", "/"))
        assert not posix.is_absolute(), f"{source} 引用了绝对路径: {target}"
        assert not re.match(r"^[A-Za-z]:", target), f"{source} 引用了盘符路径: {target}"
        resolved = (source.parent / target).resolve()
        assert resolved.is_relative_to(root), (
            f"{source.relative_to(REPO_ROOT)} 的引用越出示例目录: {target} -> {resolved}"
        )
        assert resolved.is_file(), f"{source.relative_to(REPO_ROOT)} 引用的文件不存在: {target}"


def test_min_example_template_copies_match_repo_templates() -> None:
    pairs = [
        (DOC_EXAMPLE / "base.typ", REPO_ROOT / "templates" / "document" / "base.typ"),
        (
            DOC_EXAMPLE / "components.typ",
            REPO_ROOT / "templates" / "document" / "components.typ",
        ),
        (VIS_EXAMPLE / "base.typ", REPO_ROOT / "templates" / "visual" / "base.typ"),
        (VIS_EXAMPLE / "layouts.typ", REPO_ROOT / "templates" / "visual" / "layouts.typ"),
        (
            VIS_EXAMPLE / "theme.typ",
            REPO_ROOT / "templates" / "visual" / "themes" / "engineering.typ",
        ),
    ]
    for copy_path, template_path in pairs:
        assert copy_path.is_file(), f"示例副本缺失: {copy_path}"
        assert template_path.is_file(), f"仓库模板缺失: {template_path}"
        # 工作区检出的换行符随平台/检出状态变化（索引统一 LF），
        # 一致性只比较规范化为 LF 后的内容，避免 CRLF 造成假漂移。
        copy_bytes = copy_path.read_bytes().replace(b"\r\n", b"\n")
        template_bytes = template_path.read_bytes().replace(b"\r\n", b"\n")
        assert copy_bytes == template_bytes, (
            f"示例副本与仓库模板漂移: {copy_path.relative_to(REPO_ROOT)} "
            f"!= {template_path.relative_to(REPO_ROOT)}；模板升级时须整文件重新复制"
        )


# ---------------------------------------------------------------------------
# 仓外复制编译
# ---------------------------------------------------------------------------


@NEEDS_TYPST_DOC
def test_document_min_compiles_outside_repo(tmp_path) -> None:
    workdir = _copy_example(tmp_path, DOC_EXAMPLE, "doc-min")
    pdf = _compile_example(workdir)
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    # 本机 SimSun 实测 6 页；回退字体行高略异只允许页数变化，不锁死为单点值。
    assert len(reader.pages) >= 5
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 595.28) <= 1.0
    assert abs(float(box.height) - 841.89) <= 1.0

    pages = _page_texts(pdf)
    joined = _normalized("\n".join(pages))
    for needle in (
        "合成示例技术标",
        "工程概述与编制说明",
        "作业面划分示例",
        "主要施工方法",
        "工序表（合成演示）",
        "参数表（合成演示，数值待核定）",
        "检查表（合成演示）",
        "合成工序流程示意（非施工图）",
        "检查记录长表（合成演示）",
        "合成检查部位30",
        "合成示例技术标（最小工程）",  # 页眉原文（每页重复出现）
    ):
        assert _normalized(needle) in joined, f"文档型 PDF 未找到关键文本: {needle}"

    # 自动目录页（第 2 页）记录一级标题及其实测页码 3
    toc_text = pages[1]
    assert "目" in toc_text and "录" in toc_text
    assert _line_ending_with(toc_text, "工程概述与编制说明", "3")

    # 长表续页：第 30 行所在页须同页重复题行与列标题
    late = [i for i, t in enumerate(pages) if "合成检查部位30" in _normalized(t)]
    assert late, "长表末行不在任何 PDF 页文本中"
    for idx in late:
        assert "表2-4检查记录长表（合成演示）" in _normalized(pages[idx])
        assert "检查部位（合成）" in _normalized(pages[idx])

    # 图题与来源同页（tb-image-caption 不可断块的既有约定）
    fig = [i for i, t in enumerate(pages) if "合成工序流程示意" in t]
    assert fig, "插图题注未在 PDF 文本中找到"
    for idx in fig:
        assert "图2-1合成工序流程示意（非施工图）" in _normalized(pages[idx])
        assert "尺寸及做法待核实" in pages[idx]


@NEEDS_TYPST_VIS
def test_visual_min_compiles_outside_repo(tmp_path) -> None:
    workdir = _copy_example(tmp_path, VIS_EXAMPLE, "vis-min")
    pdf = _compile_example(workdir)
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    # 每页一个 tb-visual-page 包装且内容均在一页内：页数须精确等于 7，
    # 多页即内容溢出或包装错误，少于 7 即页面丢失。
    assert len(reader.pages) == 7
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 960.0) <= 1.0
    assert abs(float(box.height) - 540.0) <= 1.0

    pages = _page_texts(pdf)
    expected_by_page = [
        ("屋面防水施工图册", "合成图册示例"),
        ("内容目录",),
        ("施工部署", "屋面防水工序、参数与检查安排"),
        ("屋面防水四道工序", "成品保护"),
        ("合成演示指标", "待核定"),
        ("参数表（合成演示）", "检查频次"),
        ("图7-1", "非施工图，尺寸及站位待核实"),
    ]
    for index, needles in enumerate(expected_by_page):
        normalized_page = _normalized(pages[index])
        for needle in needles:
            assert _normalized(needle) in normalized_page, (
                f"图册第 {index + 1} 页未找到关键文本: {needle}"
            )

    # 目录页（第 2 页）自动页码：封面 1、章节页 3、工序拆解 4、关键指标 5、参数表 6、整页大图 7
    toc_text = pages[1]
    for title, page_no in (
        ("封面", "1"),
        ("章节页", "3"),
        ("工序拆解", "4"),
        ("关键指标", "5"),
        ("参数表", "6"),
        ("整页大图", "7"),
    ):
        assert _line_ending_with(toc_text, title, page_no), (
            f"目录页未以页码 {page_no} 收尾条目: {title}"
        )
