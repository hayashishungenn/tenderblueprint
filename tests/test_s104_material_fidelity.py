"""S104 材料保真合成测试：主体 × 类型 × 有效期、固定格式件、Office 预检。

全部合成样本（tmp_path 内构造 DOCX/PPTX ZIP 包），不读真实资料、
不联网、不 OCR。覆盖任务书反例：跨企业串材、过期证书计合格、
格式件被改、外链/身份残留，并断言预检不改原件。
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.interchange.tender_materials import (
    assemble_materials,
    cert_validity_status,
    materials_from_persons,
    materials_from_reflib_index,
    materials_from_sources,
    precheck_office_file,
    verify_fixed_form,
)
from tenderblueprint.requirements.personnel import _cert_status

BASE = "2026-12-01"
SUBJECT = {"subject_id": "subj-a", "enterprise_id": "ent-a", "name": "合成企业甲"}


def _cert(mid, ent, name, expiry, subject="subj-a", **kw):
    return {
        "material_id": mid,
        "subject_id": subject,
        "enterprise_id": ent,
        "material_type": "certificate",
        "cert_name": name,
        "expiry": expiry,
        **kw,
    }


def _request(slots, **kw):
    req = {"subject": SUBJECT, "base_date": BASE, "slots": slots}
    req.update(kw)
    return req


# ---------------------------------------------------------------------------
# 有效期语义与既有人员证书状态一致
# ---------------------------------------------------------------------------


def test_validity_status_matches_personnel_semantics():
    from datetime import date

    base = date(2026, 12, 1)
    cases = [
        ({"expiry": "2027-06-30"}, "valid"),
        ({"expiry": "2026-11-30"}, "expired"),
        ({"expiry": ""}, "unknown"),
        ({"expiry": "not-a-date"}, "invalid_date"),
        ({"expiry": "长期有效"}, "unknown"),
        ({"expiry": "长期有效", "validity_basis": "注册证书载明"}, "valid"),
    ]
    for cert, expected in cases:
        assert cert_validity_status(cert, base) == expected
        assert _cert_status(cert, base) == expected


# ---------------------------------------------------------------------------
# 材料组装正反例
# ---------------------------------------------------------------------------


def test_cross_subject_rejected_and_slot_pending():
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    mats = [_cert("m-b", "ent-b", "一级建造师", "2027-06-30", subject="subj-b")]
    report = assemble_materials(_request(slots), mats)
    assert report["slots"][0]["status"] == "pending"
    assert report["pending"][0]["slot_id"] == "s1"
    codes = {r["code"] for r in report["rejected_candidates"]}
    assert "cross_subject" in codes
    assert report["complete"] is False
    assert report["blocked"] is True


def test_expired_and_unknown_validity_not_counted():
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    expired = assemble_materials(_request(slots), [_cert("m1", "ent-a", "一级建造师", "2026-11-30")])
    assert expired["slots"][0]["status"] == "pending"
    assert {r["code"] for r in expired["rejected_candidates"]} == {"expired"}

    unknown = assemble_materials(_request(slots), [_cert("m1", "ent-a", "一级建造师", "长期有效")])
    assert unknown["slots"][0]["status"] == "pending"
    assert {r["code"] for r in unknown["rejected_candidates"]} == {"unknown_validity"}

    invalid = assemble_materials(_request(slots), [_cert("m1", "ent-a", "一级建造师", "2099-13-40")])
    assert {r["code"] for r in invalid["rejected_candidates"]} == {"invalid_date"}
    assert invalid["rejected_candidates"][0]["validity_status"] == "invalid_date"


def test_missing_material_pending_not_fabricated():
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    report = assemble_materials(_request(slots), [])
    assert report["slots"][0]["status"] == "pending"
    assert report["slots"][0]["material"] is None
    assert "无同类型候选登记" in report["slots"][0]["reason"]


def test_subject_unknown_index_entry_not_matched():
    index = {"entries": [{
        "sample_id": "ref-1", "root_id": "root-a", "rel_path": "x/证书.pdf",
        "file_name": "证书.pdf", "file_type": "pdf", "category_hint": "certificate",
        "readable_status": "readable", "sha256": "a" * 64,
    }]}
    mats = materials_from_reflib_index(index)
    assert mats[0]["subject_id"] == "" and mats[0]["enterprise_id"] == ""
    slots = [{"slot_id": "s1", "material_type": "certificate"}]
    report = assemble_materials(_request(slots), mats)
    assert report["slots"][0]["status"] == "pending"
    assert {r["code"] for r in report["rejected_candidates"]} == {"subject_unknown"}


def test_valid_match_and_optional_slot():
    mats = [_cert("m1", "ent-a", "一级建造师", "2027-06-30")]
    slots = [
        {"slot_id": "req", "material_type": "certificate", "cert_name": "一级建造师"},
        {"slot_id": "opt", "material_type": "certificate", "cert_name": "注册安全工程师",
         "required": False},
    ]
    report = assemble_materials(_request(slots), mats)
    assert report["ok"] is True and report["complete"] is True
    assert report["matched"][0]["material"]["material_id"] == "m1"
    assert report["pending"][0]["slot_id"] == "opt"


def test_type_mismatch_rejected():
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "消防工程师"}]
    mats = [_cert("m1", "ent-a", "一级建造师", "2027-06-30")]
    report = assemble_materials(_request(slots), mats)
    assert report["slots"][0]["status"] == "pending"
    assert report["rejected_candidates"][0]["code"] == "type_mismatch"


def test_persons_adapter_evidence_gate():
    persons = [{
        "person_id": "p1", "name": "合成人员甲", "role": "项目经理",
        "enterprise_id": "ent-a",
        "certificates": [{"name": "一级建造师", "number": "SYN-001",
                          "expiry": "2027-06-30", "evidence_id": "ev-1"}],
    }]
    mats = materials_from_persons(persons, {})
    assert mats[0]["evidence_registered"] is False
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师",
              "subject_id": "p1"}]
    report = assemble_materials(_request(slots), mats)
    assert report["slots"][0]["status"] == "pending"
    assert report["rejected_candidates"][0]["code"] == "evidence_missing"

    mats2 = materials_from_persons(persons, {"ev-1": {"evidence_id": "ev-1"}})
    report2 = assemble_materials(_request(slots), mats2)
    assert report2["slots"][0]["status"] == "satisfied"


def test_sources_adapter():
    mats = materials_from_sources([{
        "source_id": "src-1", "path": "data/x.pdf", "type": "pdf",
        "sha256": "b" * 64, "status": "verified",
        "enterprise_id": "ent-a", "subject_id": "subj-a",
    }])
    assert mats[0]["material_id"] == "src-1"
    assert mats[0]["sha256"] == "b" * 64


def test_request_guards():
    with pytest.raises(Exception):
        assemble_materials({"slots": [{"slot_id": "s"}]}, [])
    with pytest.raises(Exception):
        assemble_materials({"subject": SUBJECT, "base_date": "bad",
                            "slots": [{"slot_id": "s"}]}, [])
    with pytest.raises(Exception):
        assemble_materials({"subject": SUBJECT, "base_date": BASE, "slots": []}, [])


# ---------------------------------------------------------------------------
# DOCX/PPTX 合成包工具
# ---------------------------------------------------------------------------

_CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">{body}</cp:coreProperties>"""

_APP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended">{body}</Properties>"""

_CUSTOM = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
 xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">{body}</Properties>"""

_DOC = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>"""


def _core_creator(name: str) -> str:
    return _CORE.format(body=f"<dc:creator>{name}</dc:creator>")


def _write_docx(path: Path, *, text="合成正文", creator="", company="",
                rels_body="", header_text=None, comments_text=None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", _DOC.format(text=text))
        if header_text is not None:
            zf.writestr(
                "word/header1.xml",
                _DOC.format(text=header_text).replace("w:document", "w:hdr").replace(
                    "w:body", "w:p"),
            )
        if comments_text is not None:
            zf.writestr("word/comments.xml", _DOC.format(text=comments_text))
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS.format(body=rels_body))
        zf.writestr("docProps/core.xml", _core_creator(creator) if creator else _CORE.format(body=""))
        zf.writestr("docProps/app.xml", _APP.format(body=f"<Company>{company}</Company>" if company else ""))
        zf.writestr("docProps/custom.xml", _CUSTOM.format(body=(
            '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="项目代号">'
            "<vt:lpwstr>SYN-104</vt:lpwstr></property>"
        )))
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ext_rel(target: str) -> str:
    return (
        '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'relationships/hyperlink" Target="{target}" TargetMode="External"/>'
    )


# ---------------------------------------------------------------------------
# 固定格式件：哈希与受保护字段
# ---------------------------------------------------------------------------


def test_fixed_form_ok_and_tamper_detected(tmp_path):
    path = _write_docx(tmp_path / "form.docx", text="投标函合成文本", creator="模板维护人")
    digest = _sha(path)
    spec = {
        "form_id": "f1", "path": str(path), "expected_sha256": digest,
        "protected_core_properties": {"creator": "模板维护人"},
        "protected_custom_properties": {"项目代号": "SYN-104"},
        "protected_text": ["投标函合成文本"],
    }
    before = path.read_bytes()
    result = verify_fixed_form(spec)
    assert result["ok"] is True
    assert result["sha256_ok"] is True
    assert result["sha256_before"] == result["sha256_after"] == digest
    assert all(c["ok"] for c in result["checks"])
    assert path.read_bytes() == before  # 只读校验，不改原件

    tampered = _write_docx(tmp_path / "form2.docx", text="被篡改文本", creator="别人")
    bad = verify_fixed_form({**spec, "path": str(tampered)})
    assert bad["ok"] is False and bad["sha256_ok"] is False
    failed_fields = {c["field"] for c in bad["checks"] if not c["ok"]}
    assert "core:creator" in failed_fields


def test_fixed_form_missing_file(tmp_path):
    result = verify_fixed_form({"form_id": "f1", "path": str(tmp_path / "nope.docx"),
                                "expected_sha256": "0" * 64})
    assert result["ok"] is False
    assert result["issues"]


# ---------------------------------------------------------------------------
# Office 预检：外链、绝对目标、身份泄漏、原件不变
# ---------------------------------------------------------------------------


def test_precheck_clean_bright_ok(tmp_path):
    path = _write_docx(tmp_path / "clean.docx", text="普通合成正文")
    before = path.read_bytes()
    mtime_before = path.stat().st_mtime_ns
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="bright")
    assert r["ok"] is True and r["error_count"] == 0
    assert r["sha256_before"] == r["sha256_after"]
    assert path.read_bytes() == before
    assert path.stat().st_mtime_ns == mtime_before  # C6：预检不改原件 mtime


def test_precheck_external_and_absolute_targets_blocked(tmp_path):
    ext = _write_docx(tmp_path / "ext.docx", rels_body=_ext_rel("https://example.invalid/x"))
    r = precheck_office_file(ext, identity_terms=[], bid_mode="bright")
    assert r["ok"] is False
    assert any(i["code"] == "external_relationship" for i in r["issues"])

    abs_path = _write_docx(tmp_path / "abs.docx", rels_body=_ext_rel(r"C:\Users\synthetic\secret.docx"))
    r2 = precheck_office_file(abs_path, identity_terms=[], bid_mode="bright")
    assert r2["ok"] is False
    assert any(i["code"] in ("external_relationship", "absolute_target") for i in r2["issues"])


def test_precheck_anonymous_identity_leak_blocked(tmp_path):
    path = _write_docx(tmp_path / "leak.docx", text="由合成企业甲编制", creator="张三（合成）",
                       company="合成企业甲",
                       comments_text="联系人合成企业甲")
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    assert r["ok"] is False
    codes = {i["code"] for i in r["issues"]}
    assert "identity_leak" in codes
    assert "metadata_identity" in codes

    bright = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="bright")
    assert bright["error_count"] == 0  # 亮标仅提示，不产生 error；泄漏项仍逐项报告
    assert bright["ok"] is True
    assert any(i["code"] == "identity_leak" and i["severity"] == "warning" for i in bright["issues"])


def test_precheck_header_leak(tmp_path):
    path = _write_docx(tmp_path / "hdr.docx", header_text="合成企业甲 页眉")
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    assert any(i["code"] == "identity_leak" for i in r["issues"])


def test_precheck_pptx_notes_leak(tmp_path):
    path = tmp_path / "deck.pptx"
    slide = ('<?xml version="1.0" encoding="UTF-8"?>'
             '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
             "<p:cSld><p:spTree/></p:cSld></p:sld>")
    notes = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        "<p:cSld><p:spTree><p:sp><p:txBody>"
        '<a:p xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<a:r><a:t>备注含合成企业甲身份</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:notes>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ppt/slides/slide1.xml", slide)
        zf.writestr("ppt/notesSlides/notesSlide1.xml", notes)
        zf.writestr("ppt/_rels/slide1.xml.rels", _DOC_RELS.format(body=_ext_rel("https://example.invalid/img.png")))
        zf.writestr("docProps/core.xml", _core_creator("合成企业甲"))
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    assert r["ok"] is False
    assert any(i["code"] == "external_relationship" for i in r["issues"])
    assert any(i["code"] == "identity_leak" for i in r["issues"])


def test_precheck_root_absolute_and_escape_targets_blocked(tmp_path):
    """B1 回归：根绝对 /etc/passwd 与 ../ 逃逸关系目标不得放行。"""
    internal_rel = (
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/image" Target="/etc/passwd"/>'
    )
    path = _write_docx(tmp_path / "rootabs.docx", rels_body=internal_rel)
    r = precheck_office_file(path, identity_terms=[], bid_mode="bright")
    assert r["ok"] is False and r["complete"] is False
    assert any(i["code"] == "package_escape_target" for i in r["issues"])

    escape_rel = (
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/image" Target="../../etc/passwd"/>'
    )
    path2 = _write_docx(tmp_path / "escape.docx", rels_body=escape_rel)
    r2 = precheck_office_file(path2, identity_terms=[], bid_mode="bright")
    assert r2["ok"] is False
    assert any(i["code"] == "package_escape_target" for i in r2["issues"])


def test_precheck_backslash_targets_blocked(tmp_path):
    """书面待核关闭：单反斜杠开头目标按根绝对从严拦截。"""
    cases = [
        ("single", r"\absolute\path.png"),
        ("etc", r"\etc\passwd"),
        ("unc", r"\\server\share\file.png"),
    ]
    for label, target in cases:
        rel = (
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            f'relationships/image" Target="{target}"/>'
        )
        path = _write_docx(tmp_path / f"bs-{label}.docx", rels_body=rel)
        r = precheck_office_file(path, identity_terms=[], bid_mode="bright")
        assert r["ok"] is False, (label, r["issues"])
        assert any(i["code"] in ("package_escape_target", "absolute_target")
                   for i in r["issues"]), (label, r["issues"])


def test_precheck_custom_xml_and_unknown_parts_not_silent(tmp_path):
    """B2 回归：customXml/未知部件/缩略图含术语须报告且 complete=false。"""
    path = tmp_path / "custom.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", _DOC.format(text="普通正文"))
        zf.writestr("customXml/item1.xml",
                    '<?xml version="1.0"?><root><v>合成企业甲藏在自定义XML</v></root>')
        zf.writestr("docProps/thumbnail.jpeg", b"\xff\xd8\xff\xe0synthetic")
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS.format(body=""))
        zf.writestr("docProps/core.xml", _CORE.format(body=""))
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    assert r["ok"] is False and r["complete"] is False
    assert any(i["code"] == "identity_leak" for i in r["issues"])
    assert any(u["code"] == "binary_part_unscanned" for u in r["unknowns"])
    assert "docProps/thumbnail.jpeg" in r["binary_parts"]


def test_precheck_revision_author_blocked(tmp_path):
    """待核：修订作者属性 w:author 含身份术语，暗标须阻断并定位。"""
    path = tmp_path / "rev.docx"
    doc = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p>"
        '<w:ins w:id="1" w:author="合成企业甲" w:date="2026-01-01T00:00:00Z">'
        "<w:r><w:t>修订插入文本</w:t></w:r></w:ins>"
        "</w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc)
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS.format(body=""))
        zf.writestr("docProps/core.xml", _CORE.format(body=""))
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    assert r["ok"] is False
    assert any(i["code"] == "revision_author" for i in r["issues"])


def test_unreadable_index_entry_not_matched():
    """B3 回归：readable=False 或无哈希的 reflib 条目不计命中。"""
    mats = materials_from_reflib_index({"entries": [{
        "sample_id": "ref-bad", "rel_path": "x/证.pdf", "file_name": "证.pdf",
        "file_type": "pdf", "category_hint": "certificate",
        "readable_status": "placeholder", "sha256": None,
        "subject_id": "subj-a", "enterprise_id": "ent-a",
    }]})
    slots = [{"slot_id": "s1", "material_type": "certificate"}]
    report = assemble_materials(_request(slots), mats)
    assert report["slots"][0]["status"] == "pending"
    assert report["rejected_candidates"][0]["code"] == "not_readable"


def test_hash_missing_reflib_entry_not_matched():
    mats = materials_from_reflib_index({"entries": [{
        "sample_id": "ref-nohash", "rel_path": "x/证.pdf", "file_name": "证.pdf",
        "file_type": "pdf", "category_hint": "certificate",
        "readable_status": "readable", "sha256": None,
        "subject_id": "subj-a", "enterprise_id": "ent-a",
    }]})
    slots = [{"slot_id": "s1", "material_type": "certificate"}]
    report = assemble_materials(_request(slots), mats)
    assert report["slots"][0]["status"] == "pending"
    assert report["rejected_candidates"][0]["code"] == "hash_missing"


def test_cert_name_exact_match_not_substring():
    """证书名口径：精确相等；「二级建造师」不得命中「一级建造师」槽位。"""
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    report = assemble_materials(_request(slots), [_cert("m1", "ent-a", "二级建造师", "2027-06-30")])
    assert report["slots"][0]["status"] == "pending"
    assert report["rejected_candidates"][0]["code"] == "type_mismatch"


def test_pending_structured_needed_and_code():
    """P2/C1：缺件 pending 带 needed 与 code，不编造。"""
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    report = assemble_materials(_request(slots), [])
    pend = report["pending"][0]
    assert pend["code"] == "missing_material"
    assert pend["needed"]["material_type"] == "certificate"
    assert pend["needed"]["cert_name"] == "一级建造师"
    assert pend["needed"]["subject_id"] == "subj-a"
    assert "validity" in pend["needed"]

    cross = assemble_materials(_request(slots), [_cert("m-b", "ent-b", "一级建造师", "2027-06-30", subject="subj-b")])
    assert cross["pending"][0]["code"] == "cross_subject"


def test_precheck_lists_all_metadata_including_empty(tmp_path):
    """P4：干净件 core/app/custom 逐项列示（含空值），0 泄漏 0 外链。"""
    path = _write_docx(tmp_path / "clean2.docx", text="普通合成正文")
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    assert r["ok"] is True and r["complete"] is True
    assert r["issue_count"] == 0
    assert "metadata_fields" in r
    assert r["metadata_fields"]["custom"] == ["项目代号"]
    assert r["custom_properties"]["项目代号"] == "SYN-104"


def test_precheck_leak_located_to_part_and_rel_id(tmp_path):
    """C4/C5：泄漏定位到部件，外链定位到关系 Id。"""
    path = _write_docx(tmp_path / "part.docx", header_text="合成企业甲 页眉",
                       rels_body=_ext_rel("https://example.invalid/x"))
    r = precheck_office_file(path, identity_terms=["合成企业甲"], bid_mode="anonymous")
    leak_locs = [i["location"] for i in r["issues"] if i["code"] == "identity_leak"]
    assert any("header1" in loc for loc in leak_locs)
    ext = [i for i in r["issues"] if i["code"] == "external_relationship"][0]
    assert ext["rel_id"] == "rId9"
    assert "rId9" in ext["location"]


def test_substring_subject_not_matched():
    """A2：主体精确匹配，包含关系不得命中（甲公司≠甲公司分公司/甲）。"""
    subject = {"subject_id": "甲公司", "enterprise_id": "ent-jia", "name": "甲公司"}
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    for holder in ("甲公司分公司", "甲"):
        mats = [_cert("m-sub", "ent-other", "一级建造师", "2027-06-30", subject=holder)]
        req = {"subject": subject, "base_date": BASE, "slots": slots}
        report = assemble_materials(req, mats)
        assert report["slots"][0]["status"] == "pending", holder
        assert {r["code"] for r in report["rejected_candidates"]} <= {"cross_subject", "subject_unknown"}


def test_validity_boundary_and_long_term_positive():
    """A3：expiry==基准日计有效；长期有效+basis 计 valid；expiry 原样回显。"""
    from datetime import date

    base = date(2026, 12, 1)
    assert cert_validity_status({"expiry": "2026-12-01"}, base) == "valid"
    assert cert_validity_status({"expiry": "2026-11-30"}, base) == "expired"
    assert cert_validity_status({"expiry": "长期有效", "validity_basis": "注册证书"}, base) == "valid"

    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    on_day = assemble_materials(_request(slots), [_cert("m1", "ent-a", "一级建造师", "2026-12-01")])
    assert on_day["slots"][0]["status"] == "satisfied"
    long_term = assemble_materials(_request(slots), [
        _cert("m1", "ent-a", "一级建造师", "长期有效", validity_basis="注册证书载明")])
    assert long_term["slots"][0]["status"] == "satisfied"
    bad = assemble_materials(_request(slots), [_cert("m1", "ent-a", "一级建造师", "2099-13-40")])
    assert bad["rejected_candidates"][0]["expiry"] == "2099-13-40"  # 原样回显不归一


def test_fixed_form_per_field_tamper_and_empty_list_fail_closed(tmp_path):
    """A4：逐字段三元组 + 未声明保护清单不得默默通过。"""
    path = _write_docx(tmp_path / "f.docx", text="格式件合成文本", creator="模板维护人")
    digest = _sha(path)
    spec = {
        "form_id": "f1", "path": str(path), "expected_sha256": digest,
        "protected_core_properties": {"creator": "模板维护人"},
        "protected_custom_properties": {"项目代号": "SYN-104"},
        "protected_text": ["格式件合成文本"],
    }
    # 每个受保护字段各改一例，逐项核 field/expected/actual
    tampered_core = _write_docx(tmp_path / "f2.docx", text="格式件合成文本", creator="别人")
    r = verify_fixed_form({**spec, "path": str(tampered_core)})
    core_check = [c for c in r["checks"] if c["field"] == "core:creator"][0]
    assert core_check == {"field": "core:creator", "expected": "模板维护人", "actual": "别人", "ok": False}

    tampered_text = _write_docx(tmp_path / "f3.docx", text="已替换正文", creator="模板维护人")
    r2 = verify_fixed_form({**spec, "path": str(tampered_text)})
    text_check = [c for c in r2["checks"] if c["field"] == "protected_text"][0]
    assert text_check["ok"] is False and text_check["actual"] == "missing"

    # 空保护清单 + 哈希未登记：不得默认通过
    bare = _write_docx(tmp_path / "f4.docx", text="x")
    r3 = verify_fixed_form({"form_id": "f1", "path": str(bare), "expected_sha256": ""})
    assert r3["ok"] is False
    assert any("未声明" in i or "期望哈希" in i for i in r3["issues"])


def test_external_targets_without_mode_blocked(tmp_path):
    """A5：无 TargetMode 的绝对 URI/盘符/UNC/根绝对均阻断（表驱动）。"""
    cases = [
        ("http", "http://example.invalid/a.png"),
        ("https", "https://example.invalid/a.png"),
        ("file", "file:///C:/synthetic/secret.png"),
        ("drive", r"C:\synthetic\secret.png"),
        ("unc", r"\\server\share\file.png"),
        ("rootabs", "/etc/passwd"),
    ]
    for label, target in cases:
        rel = (
            '<Relationship Id="rId7" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            f'relationships/image" Target="{target}"/>'
        )
        path = _write_docx(tmp_path / f"t-{label}.docx", rels_body=rel)
        r = precheck_office_file(path, identity_terms=[], bid_mode="bright")
        assert r["ok"] is False, (label, target, r["issues"])
        hit = [i for i in r["issues"] if i.get("target") == target]
        assert hit and hit[0]["rel_id"] == "rId7", (label, r["issues"])


def test_report_desensitized_no_term_table_or_body(tmp_path):
    """A8：报告不回显术语全表与正文，仅 term 单词 + 部件定位 + 计数。"""
    path = _write_docx(tmp_path / "desen.docx", text="正文含合成企业甲与另一敏感词乙",
                       creator="合成企业甲")
    terms = ["合成企业甲", "另一敏感词乙（合成）"]
    r = precheck_office_file(path, identity_terms=terms, bid_mode="anonymous")
    blob = json.dumps(r, ensure_ascii=False)
    # 术语全表不得整表出现（单个命中 term 允许），且正文原句不得回显
    assert "另一敏感词乙（合成）" not in blob
    assert "正文含合成企业甲与另一敏感词乙" not in blob
    assert any(i["code"] == "identity_leak" for i in r["issues"])


def test_pending_two_subcauses_and_selection_rule():
    """意见3/A9：无候选 vs 全被拒两类 pending；多命中登记序择一可复算。"""
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    none = assemble_materials(_request(slots), [])
    assert none["pending"][0]["code"] == "missing_material"
    assert none["pending"][0]["needed"]["rejected_refs"] == []

    all_rejected = assemble_materials(_request(slots), [
        _cert("m-exp", "ent-a", "一级建造师", "2020-01-01"),
    ])
    assert all_rejected["pending"][0]["code"] == "expired"
    assert all_rejected["pending"][0]["needed"]["rejected_refs"] == ["m-exp"]

    multi = assemble_materials(_request(slots), [
        _cert("m-first", "ent-a", "一级建造师", "2027-06-30"),
        _cert("m-second", "ent-a", "一级建造师", "2028-06-30"),
    ])
    matched = multi["matched"][0]
    assert matched["material"]["material_id"] == "m-first"
    assert matched["selection_rule"] == "登记序第一合格者"
    assert [a["material_id"] for a in matched["alternatives"]] == ["m-second"]
    # 计数自洽：被拒材料不进 matched
    assert all_rejected["summary"]["matched"] == 0


def test_precheck_ole_unsupported(tmp_path):
    """C7：OLE 旧格式标 unsupported_format，不冒充已扫。"""
    ole = tmp_path / "old.doc"
    ole.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    r = precheck_office_file(ole, identity_terms=[], bid_mode="bright")
    assert r["ok"] is False
    assert r["issues"][0]["code"] == "unsupported_format"
    assert r["sha256_before"] == r["sha256_after"]


def test_precheck_missing_and_corrupt(tmp_path):
    missing = precheck_office_file(tmp_path / "nope.docx")
    assert missing["ok"] is False
    assert missing["issues"][0]["code"] == "file_missing"

    corrupt = tmp_path / "bad.docx"
    corrupt.write_bytes(b"not a zip")
    r = precheck_office_file(corrupt)
    assert r["ok"] is False
    assert r["issues"][0]["code"] == "package_unreadable"
    assert corrupt.read_bytes() == b"not a zip"


# ---------------------------------------------------------------------------
# 集成：assemble_materials 汇总固定格式件与 Office 预检
# ---------------------------------------------------------------------------


def test_assemble_with_fixed_form_and_office(tmp_path):
    form = _write_docx(tmp_path / "form.docx", text="格式件合成文本", creator="维护人")
    office = _write_docx(tmp_path / "out.docx", text="合成企业甲外链件",
                         rels_body=_ext_rel("https://example.invalid/a"))
    slots = [{"slot_id": "s1", "material_type": "certificate", "cert_name": "一级建造师"}]
    mats = [_cert("m1", "ent-a", "一级建造师", "2027-06-30")]
    req = _request(
        slots,
        fixed_forms=[{"form_id": "f1", "path": str(form), "expected_sha256": _sha(form),
                      "protected_text": ["格式件合成文本"]}],
        office_files=[str(office)],
        identity_terms=["合成企业甲"],
        bid_mode="anonymous",
    )
    report = assemble_materials(req, mats)
    assert report["slots"][0]["status"] == "satisfied"
    assert report["fixed_forms"][0]["ok"] is True
    assert report["office_prechecks"][0]["ok"] is False  # 外链 + 身份泄漏阻断
    assert report["blocked"] is True
    assert report["summary"]["office_blocked"] == 1
    # 输出可序列化（供 S107 落盘/比对）
    json.dumps(report, ensure_ascii=False)
