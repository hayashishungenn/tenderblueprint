"""文字型 build 测试：配置、章节、PDF 校验、暗标与页数上限。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.typesetting.document import DocumentBuildError, build_document
from tenderblueprint.workflow.state import init_project, load_state


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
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
        return False
    return proc.returncode == 0 and family in (proc.stdout or "")


# make_doc_project 配置 SimSun/SimHei：断言无阻断（blockers=False / 状态
# in_progress）与标题文本完整抽取的用例缺任一字体都会触发 font_missing
# 阻断或字形缺失，故显式 skip。GitHub Windows runner 字体字形/ToUnicode
# 不完整（抽取为 \x00）时同样显式 skip（S01）；本机 Windows 真实运行。
NEEDS_SIMSUN_SIMHEI = pytest.mark.skipif(
    not (_typst_has_font("SimSun") and _typst_has_font("SimHei"))
    or (sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"),
    reason="需要 SimSun 与 SimHei 字体且字形完整（该用例断言无字体阻断/标题可抽取）",
)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_doc_project(tmp_path: Path, bid_mode: str = "bright", max_pages=None) -> Path:
    init_project(tmp_path, name="文字标测试")
    config = {
        "title": "某医院机电安装工程技术标",
        "subtitle": "施工组织设计",
        "tenderer": "某安装工程有限公司",
        "date": "2026年12月",
        "bid_mode": bid_mode,
        "font_body": "SimSun",
        "font_heading": "SimHei",
        "max_pages": max_pages,
        "chapters": [{"id": "ch1", "title": "工程概况", "path": "chapters/01.typ"}],
    }
    write_json(tmp_path / "data" / "document_config.json", config)
    (tmp_path / "chapters").mkdir(exist_ok=True)
    (tmp_path / "chapters" / "01.typ").write_text(
        """#import "../base.typ": tb-block
#tb-block("block-1")

= 工程概况

本项目为某医院综合楼机电安装工程（合成示例），建筑面积约 28,600 m²。

== 施工部署

按地下车库、门诊区、住院区、屋面设备区四个作业面组织施工。
""",
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SIMSUN_SIMHEI
def test_build_document_pdf(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    report = build_document(project)
    assert report["pages"] >= 2
    assert report["page_size_pt"] == [595.28, 841.89]
    assert report["text_chars"] > 0
    assert (project / "typesetting" / "document" / "main.typ").is_file()
    assert (project / "build" / "document" / "main.pdf").is_file()
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(project / "build" / "document" / "main.pdf")).pages)
    assert "某医院机电安装工程技术标" in text
    assert "工程概况" in text
    assert "施工部署" in text
    assert report["page_index"][0]["title"] == "工程概况"
    assert report["page_index"][0]["start_page"] >= 1
    assert (project / "build" / "document" / "page-index.json").is_file()
    assert report["block_page_index"][0]["block_id"] == "block-1"
    assert report["block_page_index"][0]["page"] >= 1
    assert report["block_page_index"][0]["pages"] == report["block_page_index"][0]["pdf_pages"]
    assert report["block_page_index"][0]["page"] == min(report["block_page_index"][0]["pages"])
    assert (project / "build" / "document" / "block-page-index.json").is_file()
    assert load_state(project)["stages"]["typesetting"]["status"] == "in_progress"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SIMSUN_SIMHEI
def test_anonymous_build_hides_tenderer(tmp_path) -> None:
    # 标题字体缺失或 GitHub Windows 字形不完整时汉字抽取为 NUL，标题断言不可靠；
    # 与同文件无阻断断言用例同一前置条件（S01）。
    project = make_doc_project(tmp_path, bid_mode="anonymous")
    build_document(project)
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(project / "build" / "document" / "main.pdf")).pages)
    assert "某安装工程有限公司" not in text
    assert "某医院机电安装工程技术标" in text


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_page_limit_blocks(tmp_path) -> None:
    project = make_doc_project(tmp_path, max_pages=1)
    long_text = "= 工程概况\n\n" + "\n\n".join(
        f"第 {i} 段：本段为合成施工组织设计内容，用于验证页数上限与分页。" for i in range(80)
    )
    (project / "chapters" / "01.typ").write_text(long_text, encoding="utf-8")
    report = build_document(project)
    assert report["blockers"] is True
    assert any(i["code"] == "page_limit_exceeded" for i in report["issues"])
    assert load_state(project)["stages"]["typesetting"]["status"] == "needs_review"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_markdown_chapter_converted(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    config = json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))
    config["chapters"][0]["path"] = "chapters/01.md"
    write_json(project / "data" / "document_config.json", config)
    (project / "chapters" / "01.md").write_text(
        "# 工程概况\n\n本工程为合成示例。\n\n## 施工部署\n\n按四个作业面组织。\n",
        encoding="utf-8",
    )
    report = build_document(project)
    assert report["pages"] >= 2
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(project / "build" / "document" / "main.pdf")).pages)
    assert "工程概况" in text and "施工部署" in text


def test_missing_config_rejected(tmp_path) -> None:
    init_project(tmp_path)
    with pytest.raises(DocumentBuildError) as exc:
        build_document(tmp_path)
    assert exc.value.code == "config_missing"


def test_missing_chapter_rejected(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    (project / "chapters" / "01.typ").unlink()
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == "chapter_missing"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_missing_font_blocks(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    config = json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))
    # 正文用已校准字体（行距解析先行），标题字体缺失仍走 font_missing 阻断路径；
    # 未校准正文字体在行距解析阶段显式报错，见 tests/test_typography.py。
    config["font_body"] = "FangSong"
    config["font_heading"] = "NoSuchFontXYZ"
    write_json(project / "data" / "document_config.json", config)
    report = build_document(project)
    assert report["blockers"] is True
    assert any(i["code"] == "font_missing" for i in report["issues"])


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_build_cli_strict(tmp_path, capsys) -> None:
    project = make_doc_project(tmp_path, max_pages=1)
    assert main(["build", "--project", str(project), "--mode", "document", "--json"]) == 0
    capsys.readouterr()
    assert main(["build", "--project", str(project), "--mode", "document", "--strict"]) == 1


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SIMSUN_SIMHEI
def test_markdown_rich_structures(tmp_path) -> None:
    from PIL import Image

    project = make_doc_project(tmp_path)
    config = json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))
    config["chapters"][0]["path"] = "chapters/01.md"
    config["max_heading_level"] = 4
    write_json(project / "data" / "document_config.json", config)
    (project / "assets").mkdir(exist_ok=True)
    Image.new("RGB", (4, 4), "white").save(project / "assets" / "pixel.png")
    (project / "chapters" / "01.md").write_text(
        "# 工程概况\n\n"
        "本工程**重点**为 `AHU-01` 设备安装。\n\n"
        "- 施工准备\n"
        "  - 临设布置\n"
        "  - 材料进场\n"
        "- 主干管安装\n\n"
        "| 参数 | 数值 |\n"
        "|---|---|\n"
        "| 面积 | 28,600 m² |\n"
        "| 工期 | 420 天 |\n\n"
        "![系统原理图](../assets/pixel.png)\n\n"
        "### 质量控制\n\n建立三检制。\n",
        encoding="utf-8",
    )
    report = build_document(project)
    assert report["blockers"] is False, report["issues"]
    typ = (project / "typesetting" / "document" / "chapters" / "01-ch1.typ").read_text(
        encoding="utf-8"
    )
    assert "#table(" in typ and "#figure(image(" in typ
    assert "- 施工准备" in typ and "  - 临设布置" in typ
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "")
        for page in PdfReader(str(project / "build" / "document" / "main.pdf")).pages
    )
    for needle in ("重点", "AHU-01", "临设布置", "28,600", "质量控制"):
        assert needle in text


@pytest.mark.parametrize(
    "body,code",
    [
        ("# 标题\n\n<div>HTML</div>\n", "markdown_html_unsupported"),
        ("# 标题\n\n![图](https://example.com/a.png)\n", "markdown_image_remote_unsupported"),
        ("# 标题\n\n### 超限标题\n", "markdown_heading_level_exceeded"),
        ("# 标题\n\n**未闭合\n", "markdown_unclosed_bold"),
        ("# 标题\n\n---\n", "markdown_block_unsupported"),
    ],
)
def test_markdown_unsupported_blocks(tmp_path, body, code) -> None:
    project = make_doc_project(tmp_path)
    config = json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))
    config["chapters"][0]["path"] = "chapters/01.md"
    config["max_heading_level"] = 2
    write_json(project / "data" / "document_config.json", config)
    (project / "chapters" / "01.md").write_text(body, encoding="utf-8")
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == code


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SIMSUN_SIMHEI
def test_markdown_typst_injection_is_escaped(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    config = json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))
    config["chapters"][0]["path"] = "chapters/01.md"
    write_json(project / "data" / "document_config.json", config)
    (project / "chapters" / "01.md").write_text(
        "# 安全测试\n\n#set page(width: 1pt)\n\n价格 $100 与 @ref。\n",
        encoding="utf-8",
    )
    report = build_document(project)
    assert report["blockers"] is False
    assert report["page_size_pt"] == [595.28, 841.89]
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "")
        for page in PdfReader(str(project / "build" / "document" / "main.pdf")).pages
    )
    assert "#set page" in text and "$100" in text


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SIMSUN_SIMHEI
def test_markdown_identifiers_with_underscore_and_star(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    config = json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))
    config["chapters"][0]["path"] = "chapters/01.md"
    write_json(project / "data" / "document_config.json", config)
    (project / "chapters" / "01.md").write_text(
        "# 型号说明\n\n设备 AHU_01 与 2*3 计算，保持原样。\n", encoding="utf-8"
    )
    report = build_document(project)
    assert report["blockers"] is False
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "")
        for page in PdfReader(str(project / "build" / "document" / "main.pdf")).pages
    )
    assert "AHU_01" in text and "2*3" in text


def test_mixed_document_reconciles_only_markdown(tmp_path) -> None:
    project = make_doc_project(tmp_path)
    path = project / "data" / "document_config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["chapters"].append({"id": "ch2", "title": "工序", "path": "chapters/02.md"})
    write_json(path, config)
    (project / "chapters" / "02.md").write_text(
        "# 工序\n\n7. 校验\n8) 检验\n", encoding="utf-8"
    )
    report = build_document(project, compile_pdf=False)
    check = report["markdown_reconciliation"]
    assert check["expected"] == check["actual"] == {
        "headings": 1, "list_items": 2, "tables": 0, "images": 0,
    }
    assert check["mismatches"] == []
    assert not any(i["code"] == "markdown_content_mismatch" for i in report["issues"])


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SIMSUN_SIMHEI
def test_slashes_and_explicit_numbers_survive_pdf(tmp_path) -> None:
    from pypdf import PdfReader

    project = make_doc_project(tmp_path)
    path = project / "data" / "document_config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["chapters"][0]["path"] = "chapters/01.md"
    write_json(path, config)
    (project / "chapters" / "01.md").write_text(
        "# 工程概况\n\nA区 // 未经验收严禁覆盖\n\n"
        "**复检 // 记录**\n\n7. 校验\n8) 检验\n", encoding="utf-8"
    )
    report = build_document(project)
    text = "".join(
        (page.extract_text() or "") for page in PdfReader(project / report["pdf"]).pages
    )
    text = "".join(text.split())
    assert "A区//未经验收严禁覆盖" in text
    assert "复检//记录" in text
    assert "7.校验" in text and "8.检验" in text
    assert report["markdown_reconciliation"]["mismatches"] == []
