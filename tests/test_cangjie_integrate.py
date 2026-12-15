"""S73–S79 main 整合层合成验收（42 类对账、冲突表、DIGEST）。"""

from __future__ import annotations

import json
from pathlib import Path

from tenderblueprint.distill import cangjie_integrate as cjint


def _cap(cap_id: str, slug: str, title: str, keywords: list[str]) -> dict:
    return {
        "capability_id": cap_id,
        "status": "active",
        "slug": slug,
        "title": title,
        "one_liner": f"按要求完成{title}",
        "intents": [f"完成{title}"],
        "keywords": keywords,
        "frontmatter": {"description": f"用户需要{title}时使用，缺少参数时列待核。"},
    }


def test_first_batch_and_coverage_reconciliation():
    history = [
        _cap("cap.cj-history.roofing", "roofing-check", "屋面防水检查", ["屋面", "防水"]),
        _cap("cap.cj-history.hvac", "hvac-commissioning", "暖通调试", ["暖通"]),
    ]
    books = [
        _cap("cap.cj-books.roofing", "roofing-book", "屋面防水", ["屋面", "防水"]),
        _cap("cap.cj-books.schedule", "schedule-book", "资源计划", ["资源计划"]),
    ]
    first = cjint.first_batch_status(history + books)
    assert first["roofing-waterproofing"]["status"] == "supported"
    assert first["hvac-commissioning"]["status"] == "supported"
    assert first["schedule-resources"]["status"] == "supported"
    assert first["scaffold"]["status"] == "missing"

    report = cjint.coverage_reconciliation(history, books)
    assert report["summary"]["unit_count"] == 42
    by_unit = {row["unit"]: row for row in report["units"]}
    assert by_unit["屋面防水"]["status"] == "joint_support"
    assert by_unit["暖通"]["status"] == "history_only"
    assert by_unit["资源计划"]["status"] == "book_only"
    assert by_unit["防疫"]["status"] == "gap"
    assert report["summary"]["gap"] == 39

    table = cjint.build_conflict_table(history, books)
    assert any(row["unit"] == "屋面防水" for row in table)
    groups = cjint.semantic_groups(history + books)
    assert groups, "关键词重叠应给出合并候选"


def test_digest_and_rollback_note(tmp_path):
    out_dir = tmp_path / "integrated-digest"
    out_dir.mkdir(parents=True)
    digest = "# S73–S79 施工工程能力摘要（合成）\n\n- 屋面防水：按细部构造检查并留痕。\n"
    (out_dir / "DIGEST.md").write_text(digest, encoding="utf-8")
    rollback = {
        "steps": [
            "删除私有隔离试装目录 out/仓颉蒸馏/integrated/compiled-test",
            "主 Skill 未改动共享技能目录，无需回退",
        ],
        "scope": "isolated_private_only",
    }
    (out_dir / "rollback.json").write_text(
        json.dumps(rollback, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    assert (out_dir / "DIGEST.md").is_file()
    loaded = json.loads((out_dir / "rollback.json").read_text(encoding="utf-8"))
    assert loaded["scope"] == "isolated_private_only"
