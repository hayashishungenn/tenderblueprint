"""图片型 build 测试：16:9、页数上限、页面尺寸与 Markdown 页面。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.typesetting.visual import VisualBuildError, build_visual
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


# make_visual_project 配置 Source Han Sans：断言状态 in_progress（无阻断）
# 的用例缺该字体会触发 font_missing 阻断，故显式 skip。
NEEDS_SOURCE_HAN_SANS = pytest.mark.skipif(
    not _typst_has_font("Source Han Sans"),
    reason="需要 Source Han Sans 字体（该用例断言无字体阻断）",
)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_visual_project(tmp_path: Path, max_pages=None) -> Path:
    init_project(tmp_path, name="图册测试")
    config = {
        "title": "某医院机电安装工程技术图册",
        "subtitle": "施工组织与工序",
        "width_cm": 33.867,
        "height_cm": 19.05,
        "margin_cm": 1.2,
        "font_family": "Source Han Sans",
        "font_size_pt": 10,
        "page_numbering": True,
        "max_pages": max_pages,
        "pages": [
            {"id": "cover", "title": "项目概况", "path": "pages/01.typ"},
            {"id": "process", "title": "施工工序", "path": "pages/02.typ"},
        ],
    }
    write_json(tmp_path / "data" / "visual_config.json", config)
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "01.typ").write_text(
        '#import "../base.typ": tb-kicker, tb-title\n'
        "#tb-kicker[01 / 项目概况]\n#tb-title[某医院综合楼机电安装工程]\n",
        encoding="utf-8",
    )
    (tmp_path / "pages" / "02.typ").write_text(
        '#import "../base.typ": tb-kicker, tb-title, tb-card\n'
        "#tb-kicker[02 / 施工工序]\n#tb-title[机电安装主工序]\n"
        "#grid(columns: (1fr, 1fr), gutter: 12pt, "
        "tb-card([预留预埋], [套管、预留洞]), tb-card([调试验收], [试压、联动]))\n",
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SOURCE_HAN_SANS
def test_build_visual_pdf(tmp_path) -> None:
    project = make_visual_project(tmp_path)
    report = build_visual(project)
    assert report["mode"] == "visual"
    assert report["pages"] == 2
    width, height = report["page_size_pt"]
    assert abs(width - 960.0) < 1.0 and abs(height - 540.0) < 1.0
    assert report["text_chars"] > 0
    assert (project / "typesetting" / "visual" / "main.typ").is_file()
    assert (project / "build" / "visual" / "main.pdf").is_file()
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(project / "build" / "visual" / "main.pdf")).pages)
    assert "某医院综合楼机电安装工程" in text
    assert "机电安装主工序" in text
    assert [i["pdf_page"] for i in report["page_index"]] == [1, 2]
    assert all(i["title_found"] for i in report["page_index"])
    assert (project / "build" / "visual" / "page-index.json").is_file()
    assert load_state(project)["stages"]["typesetting"]["status"] == "in_progress"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_visual_page_limit_blocks(tmp_path) -> None:
    project = make_visual_project(tmp_path, max_pages=1)
    report = build_visual(project)
    assert report["blockers"] is True
    assert any(i["code"] == "page_limit_exceeded" for i in report["issues"])
    assert load_state(project)["stages"]["typesetting"]["status"] == "needs_review"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_visual_page_size_override_blocks(tmp_path) -> None:
    project = make_visual_project(tmp_path)
    page = project / "pages" / "01.typ"
    page.write_text(
        '#set page(paper: "a4")\n#text[覆盖页面尺寸测试]\n', encoding="utf-8"
    )
    report = build_visual(project)
    assert any(i["code"] == "page_override_detected" for i in report["issues"])
    assert report["blockers"] is True


def test_visual_missing_page(tmp_path) -> None:
    project = make_visual_project(tmp_path)
    (project / "pages" / "02.typ").unlink()
    with pytest.raises(VisualBuildError) as exc:
        build_visual(project)
    assert exc.value.code == "page_missing"


def test_visual_missing_config(tmp_path) -> None:
    init_project(tmp_path)
    with pytest.raises(VisualBuildError) as exc:
        build_visual(tmp_path)
    assert exc.value.code == "config_missing"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_document_cli_rejects_album(tmp_path) -> None:
    project = make_visual_project(tmp_path, max_pages=1)
    for option in ("--json", "--strict"):
        with pytest.raises(SystemExit) as exc:
            main(["build", "--project", str(project), "--mode", "visual", option])
        assert exc.value.code == 2
    assert not (project / "build" / "visual" / "main.pdf").exists()
    assert build_visual(project)["blockers"]


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@pytest.mark.parametrize("resource", ["assets", "plans"])
def test_visual_rebuild_discards_removed_resources(tmp_path, resource) -> None:
    from pypdf import PdfReader

    project = make_visual_project(tmp_path)
    source = project / resource
    source.mkdir(exist_ok=True)
    (source / "obsolete.txt").write_text("OLD-PROJECT", encoding="utf-8")
    (project / "pages" / "02.typ").write_text(
        f'#read("../{resource}/obsolete.txt")', encoding="utf-8"
    )
    report = build_visual(project)
    pdf = project / report["pdf"]
    assert "OLD-PROJECT" in PdfReader(pdf).pages[1].extract_text()
    source.rename(project / "moved")
    with pytest.raises(VisualBuildError) as exc:
        build_visual(project)
    assert exc.value.code == "pdf_build_failed"
    assert not (project / "typesetting" / "visual" / resource / "obsolete.txt").exists()
    assert not pdf.exists()


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_visual_overflow_blocks_and_uses_real_page_anchor(tmp_path) -> None:
    from pypdf import PdfReader

    project = make_visual_project(tmp_path)
    (project / "pages" / "01.typ").write_text(
        "项目概况\n\n" + "LongText " * 4000, encoding="utf-8"
    )
    (project / "pages" / "02.typ").write_text("ENDMARK", encoding="utf-8")
    report = build_visual(project)
    assert report["pages"] > 2
    assert report["blockers"] is True
    assert any(
        i["code"] == "visual_page_count_mismatch" and i["severity"] == "error"
        for i in report["issues"]
    )
    pdf = PdfReader(project / report["pdf"])
    assert "ENDMARK" in pdf.pages[-1].extract_text()
    assert report["page_index"][1]["pdf_page"] == len(pdf.pages)
    assert report["page_index"][1]["title_found"] is False


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_visual_empty_text_across_pages_blocks(tmp_path) -> None:
    project = make_visual_project(tmp_path)
    path = project / "data" / "visual_config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["page_numbering"] = False
    write_json(path, config)
    for page in config["pages"]:
        (project / page["path"]).write_text("#rect(width: 1cm, height: 1cm)", encoding="utf-8")
    report = build_visual(project)
    assert report["pages"] == 2
    assert report["text_chars"] == 0
    assert report["blockers"] is True
    assert any(i["code"] == "pdf_no_text" for i in report["issues"])
