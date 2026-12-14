"""交付快照、匿名成品、事务回滚与草稿隔离回归。"""

import json
import shutil

import pytest

from tenderblueprint.quality import export as delivery
from tenderblueprint.workflow.state import load_state
from test_export import (
    add_visual,
    make_pdf,
    make_project,
    refresh_review,
    strip_creator_metadata,
    write_json,
)

pytestmark = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in (root / "deliverables").rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize("mode", ["document", "visual"])
def test_r03_pdf_replaced_after_approval(tmp_path, monkeypatch, mode):
    root = make_project(tmp_path)
    add_visual(root)
    refresh_review(root)
    delivery.export_project(root, include_visual=True)
    before = snapshot(root)
    original = delivery._validate_typography_gate

    def edit_after_gate(path):
        result = original(path)
        make_pdf(root / "build" / mode / "main.pdf", content="未经审核的替换内容")
        return result

    monkeypatch.setattr(delivery, "_validate_typography_gate", edit_after_gate)
    with pytest.raises(delivery.ExportError, match="哈希不一致"):
        delivery.export_project(root, include_visual=True)
    assert snapshot(root) == before


def _strip_all_creator(root) -> None:
    """R2.1.2 后 require_anonymity 按暗标检查：签认前去 Creator。"""
    for mode in ("document", "visual"):
        pdf = root / "build" / mode / "main.pdf"
        if pdf.is_file():
            strip_creator_metadata(pdf)


def test_r04_scan_published_names(tmp_path):
    root = make_project(tmp_path)
    add_visual(root)
    _strip_all_creator(root)
    refresh_review(root)
    write_json(root / "data/persons.json", [{"person_id": "p1", "name": "交付测试"}])
    result = delivery.export_project(root, include_visual=True, require_anonymity=True)
    paths = [root / "deliverables/public" / f["output"] for f in result["files"]]
    assert all("交付测试" not in p.name for p in paths)
    assert delivery.scan_anonymity(root, pdf_paths=paths)["summary"]["hits"] == 0
    scan = json.loads((root / "review/anonymity-report.json").read_text(encoding="utf8"))
    assert [p["file"] for p in scan["files"]] == [p.as_posix() for p in paths]
    # 固定成品名中的命中也需要阻断。
    write_json(root / "data/persons.json", [{"person_id": "p1", "name": "technical-document"}])
    with pytest.raises(delivery.ExportError) as exc:
        delivery.export_project(root, require_anonymity=True)
    assert exc.value.code == "anonymity_hits"
    assert (root / exc.value.details["report"]).is_file()
    saved = json.loads((root / "review/anonymity-report.json").read_text(encoding="utf8"))
    assert saved == scan


@pytest.mark.parametrize("failure", ["record", "manifest", "state"])
def test_r05_failed_publish_restores_all_outputs(tmp_path, monkeypatch, failure):
    root = make_project(tmp_path)
    _strip_all_creator(root)
    refresh_review(root)
    write_json(root / "data/persons.json", [{"person_id": "p1", "name": "交付测试"}])
    delivery.export_project(root, require_anonymity=True)
    before = snapshot(root)
    report_path = root / "review/anonymity-report.json"
    report = report_path.read_bytes()
    make_pdf(root / "build/document/main.pdf", content="第二版内容")
    _strip_all_creator(root)
    refresh_review(root)
    before_state = load_state(root)

    def fail(*args, **kwargs):
        raise OSError("模拟磁盘空间不足")

    if failure == "record":
        write = delivery.atomic_write_json

        def fail_record(path, data):
            if path.name == "export-record.json":
                fail()
            return write(path, data)

        monkeypatch.setattr(delivery, "atomic_write_json", fail_record)
    elif failure == "manifest":
        replace = delivery.os.replace

        def fail_once(source, target):
            if target == root / "deliverables/public/manifest.json":
                monkeypatch.setattr(delivery.os, "replace", replace)
                fail()
            return replace(source, target)

        monkeypatch.setattr(delivery.os, "replace", fail_once)
    else:
        monkeypatch.setattr(delivery, "save_state", fail)

    with pytest.raises((delivery.ExportError, OSError), match="模拟磁盘空间不足"):
        delivery.export_project(root, require_anonymity=True)
    assert snapshot(root) == before
    assert report_path.read_bytes() == report
    assert load_state(root) == before_state


def test_r41_draft_keeps_formal_record_and_artifacts(tmp_path):
    root = make_project(tmp_path)
    delivery.export_project(root)
    before = snapshot(root)
    make_pdf(root / "build/document/main.pdf", content="草稿版")
    for _ in range(2):
        delivery.export_project(root, draft=True)
    after = snapshot(root)
    assert all(after[k] == v for k, v in before.items())
    assert json.loads(after["deliverables/internal/draft-export-record.json"])["draft"]
    stage = load_state(root)["stages"]["delivery"]
    assert stage["status"] == "completed"
    paths = [a["path"] for a in stage["artifacts"]]
    assert len(paths) == len(set(paths)) == 4
    assert set(paths) == {
        "deliverables/public/manifest.json", "deliverables/draft/manifest.json",
        "deliverables/internal/export-record.json", "deliverables/internal/draft-export-record.json",
    }


@pytest.mark.parametrize("problem", ["malformed", "mismatch", "unknown", "nested", "replaced"])
def test_r04_unverified_previous_files_block_anonymous_export(tmp_path, problem):
    root = make_project(tmp_path)
    _strip_all_creator(root)
    refresh_review(root)
    result = delivery.export_project(root)
    public = root / "deliverables/public"
    old = public / result["files"][0]["output"]
    assert "交付测试" in old.name
    write_json(root / "data/persons.json", [{"person_id": "p1", "name": "交付测试"}])
    if problem == "malformed":
        (public / "manifest.json").write_bytes(b"{")
    elif problem == "mismatch":
        record = result["public_manifest"]
        record["files"][0]["output"] = "other.pdf"
        write_json(public / "manifest.json", record)
    elif problem == "replaced":
        old.write_bytes(b"changed")
    else:
        folder = public if problem == "unknown" else public / "personnel"
        folder.mkdir(exist_ok=True)
        (folder / "实名.PDF").write_bytes(old.read_bytes())
    (public / "notes.txt").write_bytes(b"unmanaged")
    before = snapshot(root)
    with pytest.raises(delivery.ExportError) as exc:
        delivery.export_project(root, require_anonymity=True)
    assert exc.value.code == (
        "export_unmanaged_pdf" if problem in ("unknown", "nested") else "export_previous_invalid"
    )
    assert snapshot(root) == before


def test_r04_unmanaged_pdf_without_manifest_blocks_first_export(tmp_path):
    root = make_project(tmp_path)
    _strip_all_creator(root)
    refresh_review(root)
    write_json(root / "data/persons.json", [{"person_id": "p1", "name": "交付测试"}])
    public = root / "deliverables/public"
    (public / "实名.pdf").write_bytes(b"unmanaged")
    before = snapshot(root)
    with pytest.raises(delivery.ExportError) as exc:
        delivery.export_project(root, require_anonymity=True)
    assert exc.value.code == "export_unmanaged_pdf"
    assert snapshot(root) == before


def test_r04_managed_bright_to_anonymous_preserves_notes(tmp_path):
    root = make_project(tmp_path)
    _strip_all_creator(root)
    refresh_review(root)
    write_json(root / "data/persons.json", [{"person_id": "p1", "name": "交付测试"}])
    before = delivery.export_project(root)
    public = root / "deliverables/public"
    note = public / "notes.txt"
    note.write_bytes(b"unmanaged")
    after = delivery.export_project(root, require_anonymity=True)
    assert not (public / before["files"][0]["output"]).exists()
    assert [p.name for p in public.glob("*.pdf")] == [after["files"][0]["output"]]
    assert note.read_bytes() == b"unmanaged"
