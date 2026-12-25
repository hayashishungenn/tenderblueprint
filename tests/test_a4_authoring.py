import json
import shutil
from pathlib import Path

import pytest
from pypdf import PdfReader

from tenderblueprint.distill.standard_project import prepare_document
from tenderblueprint.evaluation.review import build_review_plan
from tenderblueprint.quality.export import export_project
from tenderblueprint.quality.visual_review import update_page_status
from tenderblueprint.requirements.response_plan import reconcile
from tenderblueprint.typesetting.build_inputs import digest
from tenderblueprint.typesetting.document import build_document
from tenderblueprint.workflow.state import init_project, atomic_write_json as save


def fixture(root, discipline="机电安装", revised=False):
    init_project(root, name="合成" + discipline)
    anonymous = discipline == "改造"
    layout = dict(title="合成" + discipline + "施工组织设计", chapters=[], restart_body=True,
                  page_count_scope="body", front_numbering="i", max_pages=15,
                  bid_mode="anonymous" if anonymous else "bright",
                  style_profile="strict-anonymous" if anonymous else "traditional")
    if discipline == "房建总包":
        layout.update(margin_left_cm=2, gutter_cm=0.6, margin_right_cm=2.2, margin_bottom_cm=2, margin_top_cm=3)
    save(root / "data/document_config.json", layout)
    save(root / "data/evidence.json", [{"evidence_id": "e1", "source_id": "s1", "review_status": "verified",
                                        "locator": {"page": 1}, "excerpt": "合成工期要求"}])
    docs = []
    for i, text in enumerate(["工序安排必须满足移交要求\n进度\f组织10分\n资源8分\n附加要求",
                              "施工部署必须交代验收条件", "取消附加要求"]):
        f = root / f"input/{i}.txt"
        f.parent.mkdir(exist_ok=True)
        f.write_text(text, encoding="utf-8")
        docs.append(dict(kind=["招标", "答疑", "补遗"][i], version=str(i), path=f"input/{i}.txt",
                         sha256=digest(f), entries=[]))
    def event(i, rid, quote, **options):
        docs[i]["entries"].append(dict(event_id=str(i)+rid, req_id=rid, owner="编制组", budget=3,
                                       verified=True, anchor=dict(page=1, end_page=2 if not i else 1,
                                                                  excerpt=quote), **options))
    event(0, "a", "工序安排", category="mandatory")
    event(0, "b", "进度组织10分", category="score", score=10, group="G")
    event(0, "c", "资源8分", category="score", score=8, group="G")
    event(0, "d", "附加要求", category="format")
    event(1, "a", "施工部署", category="mandatory", previous="0a", operation="replace")
    event(2, "d", "取消附加要求", previous="0d", operation="delete")
    blocks = []
    for i, action in enumerate(["交接前完成工作面检查并将结果附入记录", "现场材料分批报验并登记领用时间",
                                "隐蔽验收通过后再办理下道工序移交"]):
        blocks.append(dict(qualified_id=f"module/b{i}", req_ids=["a", "b", "c"],
                           text=discipline + action + "。项目经理为{{manager}}，计划开工{{start}}，峰值{{peak}}人。",
                           evidence_ids=["e1"], new_page=i > 0))
    pack = root / "input/pack.json"
    save(pack, dict(status="approved", discipline=discipline, chapters=[
        dict(chapter_id="one", title="实施要求", render_blocks=blocks[:2]),
        dict(chapter_id="two", title="实施要求", render_blocks=blocks[2:])]))
    spec = dict(documents=docs, discipline=discipline, groups=[dict(group_id="G", mode="mutex", cap=9)],
                package=dict(path="input/pack.json", sha256=digest(pack), authorized_by="样例负责人"),
                plan=dict(start="2027-01-05" if revised else "2027-01-04",
                          calendar=dict(calendar_id="C", workweek=[1, 2, 3, 4, 5],
                                        holidays=[dict(date="2027-01-06")] if revised else []),
                          daily_workers=[4, 13 if revised else 8, 6], check_date="2026-12-25",
                          manager=dict(name="合成乙" if revised else "合成甲", experience="同类工序管理",
                                       certificate=dict(expiry="2028-04-05"))))
    save(root / "data/authoring.json", spec)
    return spec


@pytest.mark.parametrize("suffix", ["dxf", "dwg"])
def test_cad_cli_anchor(tmp_path, monkeypatch, capsys, suffix):
    from tenderblueprint.cli import main
    from tenderblueprint.ingest import cad_cli

    init_project(tmp_path, name="图纸联动")
    path = tmp_path / "input" / f"合成 & 图.{suffix}"
    path.write_bytes(b"synthetic")
    inspect = dict(ok=True, active_layout="Model", texts=[dict(handle="30", text="合成给排水说明")])
    monkeypatch.setattr(cad_cli, "_executable", lambda: "maiyulao-cad")

    def run(binary, *args):
        if args == ("--version",):
            return "maiyulao-cad test"
        assert args == ("inspect", str(path.resolve()), "--full", "--json")
        return json.dumps({"inspect": inspect})

    monkeypatch.setattr(cad_cli, "_run", run)
    args = ["ingest", "--project", str(tmp_path), "--cad", "--json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["cad"]["texts"] == 1
    anchor = dict(handle="30", layout="Model", excerpt="给排水说明")
    entry = dict(req_id="a", event_id="e", category="mandatory", anchor=anchor, verified=True)
    doc = dict(path="input/" + path.name, version="1", kind="cad", sha256=digest(path), entries=[entry])
    result = reconcile(tmp_path, [doc])
    assert "a" in result["active"] and cad_cli.REPORT in result["inputs"]
    anchor["handle"] = "31"
    assert reconcile(tmp_path, [doc])["pending"]
    anchor["handle"] = "30"
    inspect["texts_truncated"] = True
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["cad"]["needs_review"] == 1
    assert reconcile(tmp_path, [doc])["pending"]
    monkeypatch.setattr(cad_cli, "_run", lambda *args: "invalid")
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "cad_inspect_failed"
    monkeypatch.setattr(cad_cli, "_executable", lambda: None)
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "cad_unavailable"
    assert reconcile(tmp_path, [doc])["pending"]


def test_prepare_cli(tmp_path, capsys):
    from tenderblueprint.cli import main

    args = ["build", "--project", str(tmp_path), "--json"]
    spec = fixture(tmp_path)
    assert main([*args, "--prepare-only"]) == 0
    assert json.loads(capsys.readouterr().out)["register"]["active"]
    assert not (tmp_path / "build/document/main.pdf").exists()
    assert main([*args, "--prepare", "--no-pdf"]) == 0
    assert json.loads(capsys.readouterr().out)["pdf"] is None
    spec["package"]["sha256"] = "0" * 64
    save(tmp_path / "data/authoring.json", spec)
    assert main([*args, "--prepare"]) == 1
    assert json.loads(capsys.readouterr().out)["details"]["pending"][0]["reason"] == "package_unavailable"
    save(tmp_path / "data/authoring.json", {})
    assert main([*args, "--prepare-only"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "authoring_input_invalid"


def test_trace_and_merge(tmp_path):
    spec = fixture(tmp_path)
    documents = spec["documents"]
    report = reconcile(tmp_path, documents*2)
    assert len(report["history"]) == 2 and len(report["active"]) == 3
    assert not report["pending"]
    documents[0]["entries"][1]["score"] = 11
    assert reconcile(tmp_path, documents)["pending"][0]["reason"] == "score_conflict"
    documents[0]["entries"][1]["score"] = 10
    assert not prepare_document(tmp_path)["conflicts"]
    local = tmp_path / "chapters/response-one.typ"
    local.write_text("人工改稿", encoding="utf-8")
    assert not prepare_document(tmp_path)["conflicts"]
    assert local.read_text(encoding="utf-8") == "人工改稿"
    spec["plan"]["daily_workers"][0] = 15
    save(tmp_path / "data/authoring.json", spec)
    conflict = prepare_document(tmp_path)["conflicts"][0]
    assert conflict["local"] == "人工改稿" and "15人" in conflict["incoming"]
    spec["plan"]["manager"]["certificate"]["expiry"] = "2025-01-01"
    save(tmp_path / "data/authoring.json", spec)
    assert prepare_document(tmp_path)["certificate"]["status"] == "expired"


def test_merged_cell_and_scan(tmp_path):
    xl = pytest.importorskip("openpyxl")
    book = xl.Workbook()
    book.active.merge_cells("A1:B1")
    book.active["A1"] = "格式要求"
    f = tmp_path / "input.xlsx"
    book.save(f)
    doc = dict(path=f.name, version="v1", kind="招标", sha256=digest(f),
               entries=[dict(event_id="v", req_id="r", verified=True, category="format",
                             anchor=dict(sheet="Sheet", cell="B1", excerpt="格式要求"))])
    assert reconcile(tmp_path, [doc])["active"]["r"]["category"] == "format"
    assert reconcile(tmp_path, [dict(doc, entries=[])])["pending"][0]["reason"] == "unread_material"


@pytest.mark.parametrize("value,reason", [
    ("旧标段施工方法", "foreign_content"), ("投入120人", "unverified_number"),
    ("计划开工2024-01-01", "commitment_conflict"), ("峰值8台", "commitment_conflict"),
])
def test_bad_content(tmp_path, value, reason):
    spec = fixture(tmp_path)
    spec["old_names"] = ["旧标段"]
    pack = tmp_path / spec["package"]["path"]
    obj = json.loads(pack.read_bytes())
    obj["chapters"][0]["render_blocks"][0].update(text=value, numbers_verified=reason != "unverified_number")
    save(pack, obj)
    spec["package"]["sha256"] = digest(pack)
    save(tmp_path / "data/authoring.json", spec)
    item = prepare_document(tmp_path)["register"]["pending"][0]
    assert (item["reason"], item["block_id"]) == (reason, "module/b0")
    assert not (tmp_path / "chapters/response-one.typ").exists()


@pytest.mark.skipif(not shutil.which("typst"), reason="需要 Typst")
def test_review_and_revocation(tmp_path):
    fixture(tmp_path)
    prepare_document(tmp_path)
    report = build_document(tmp_path)
    assert not report["blockers"], report["issues"]
    assert report["response_index"]["rows"][0]["pages"] == [3, 4, 5]
    assert report["response_index"]["total_max"] == 9
    assert report["counted_pages"] == report["pages"] - 2
    plan = build_review_plan(tmp_path)
    assert plan["page_checks"]["3"]
    update_page_status(tmp_path, 3, "rejected", "遮挡", reviewer="样例", synthetic=True)
    update_page_status(tmp_path, 3, "reviewed", "复核", reviewer="样例", synthetic=True)
    review = json.loads((tmp_path / "review/visual-review.json").read_bytes())
    assert [item["status"] for item in review["pages"][2]["history"]] == ["rejected", "reviewed"]
    save(tmp_path / "data/evidence.json", [])
    changed = build_document(tmp_path)
    assert changed["blockers"] and not changed["response_index"]["rows"][0]["complete"]
    detail = tmp_path / "chapters/response-one.typ"
    detail.write_text(detail.read_text(encoding="utf-8") + "\n新增复核内容。\n", encoding="utf-8")
    assert any(i["code"] == "manual_revision" for i in build_document(tmp_path)["issues"])
    assert build_review_plan(tmp_path)["page_checks"]["3"]
    review = json.loads((tmp_path / "review/visual-review.json").read_bytes())
    assert review["pages"][2]["status"] == "pending"


@pytest.mark.skipif(not shutil.which("typst"), reason="需要 Typst")
def test_long_table_and_references(tmp_path):
    init_project(tmp_path, name="长表测试")
    save(tmp_path / "data/document_config.json", dict(title="工程", bid_mode="bright",
         chapters=[dict(id="a", title="施工部署", path="chapters/a.typ")],
         page_count_scope="exclude_cover", max_pages=1))
    f = tmp_path / "chapters/a.typ"
    f.parent.mkdir(exist_ok=True)
    f.write_text('#import "../components.typ": *\n= 施工部署\n'
                 '#tb-numbered(table(columns: 1, [记录]), [现场记录], "record", kind: table)\n'
                 '参见 #tb-reference("record")。\n'
                 '#tb-long-table(([序号], [检查项]), range(130).map(n => ([#n], [检查设备])), caption: [明细])',
                 encoding="utf-8")
    result = build_document(tmp_path)
    assert result["counted_pages"] == result["pages"] - 1 and result["blockers"]
    pages = PdfReader(tmp_path / "build/document/main.pdf").pages
    text = ["".join(p.extract_text().split()) for p in pages]
    assert sum("续表" in t for t in text) >= 2
    assert "参见表1" in "".join(text)


def acceptance(root):
    for discipline in ("机电安装", "房建总包", "改造"):
        for revised in (False, True):
            p = root / (discipline + ("变更" if revised else "基线"))
            fixture(p, discipline, revised)
            assert not prepare_document(p)["register"]["pending"]
            report = build_document(p)
            assert not report["blockers"], report["issues"]
            build_review_plan(p)
            export_project(p, draft=True)
            pdf, = (p / "deliverables/draft").glob("*.pdf")
            assert digest(pdf) == report["pdf_sha256"]
            pages = PdfReader(pdf).pages
            texts = ["".join(x.extract_text().split()) for x in pages]
            assert "目录" in texts[1] and texts[2].endswith("1"), texts[2][-40:]
            assert all(abs(float(page.mediabox.width)-595.28) < 1 for page in pages)
            manager = "项目经理" if discipline == "改造" else ("合成乙" if revised else "合成甲")
            assert all(manager in texts[n] for n in (2, 3, 4))
            assert ("2027-01-08" if revised else "2027-01-06") in "".join(texts)
            assert ("13人" if revised else "8人") in texts[2]
            assert all(row["pages"] == [3, 4, 5] and row["complete"] for row in report["response_index"]["rows"])
            print(p.name, len(pages), digest(pdf)[:16])


if __name__ == "__main__":
    import sys
    acceptance(Path(sys.argv[1]).resolve())
