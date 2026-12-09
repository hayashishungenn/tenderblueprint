"""文字型 build 测试：配置、章节、PDF 校验、暗标与页数上限。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.typesetting.document import DocumentBuildError, build_document
from tenderblueprint.workflow.state import init_project, load_state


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
    assert (project / "build" / "document" / "block-page-index.json").is_file()
    assert load_state(project)["stages"]["typesetting"]["status"] == "in_progress"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_anonymous_build_hides_tenderer(tmp_path) -> None:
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
    config["font_body"] = "NoSuchFontXYZ"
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
