import json

from tenderblueprint.distill.catalog_coverage import UNIT_DEFS
from tenderblueprint.distill.draft_coverage import draft_coverage


def test_all_units_in_catalog_order():
    names = [name for _, name, _ in UNIT_DEFS]
    empty = draft_coverage([])
    assert empty["gaps"] == names
    assert empty["covered"] == 0
    report = draft_coverage([{"title": name + "·试样"} for name in names])
    assert report["total"] == report["covered"] == 42
    assert report["gaps"] == []
    assert list(report["counts"]) == names
    assert [c["covered"] for c in report["categories"].values()] == [8, 10, 8, 8, 8]
    assert report["draft_only"] is True
    assert report["approved"] == report["callable"] == 0


def test_variants_do_not_inflate_coverage():
    report = draft_coverage([
        {"title": "冬期施工·保温", "status": "approved"},
        {"title": " 冬季施工 ·给排水"},
        {"topic": "冬季", "title": "钢筋·交接"},
        {"title": "雨期施工·降水", "topic": " "},
        {"title": "施工平面"},
    ])
    assert report["covered"] == 3
    assert report["card_count"] == 5
    assert report["counts"]["冬期施工"] == 3
    assert report["counts"]["雨季施工"] == report["counts"]["阶段平面"] == 1
    assert report["categories"]["季节及应急"] == {"covered": 2, "total": 8}
    assert report["unmatched"] == []
    assert report["approved"] == report["callable"] == 0
    assert len(report["gaps"]) == 39


def test_partial_unknown_and_private_titles_do_not_escape():
    report = draft_coverage([
        {"title": "防水·屋面"},
        {"title": "屋面"},
        {"title": "钢"},
        {"title": "钢筋·内部样本", "topic": "尚未登记"},
        {"title": "屋面防水·节点", "topic": ["屋面防水"]},
        {"title": "屋面防水·内部样本"},
        {},
    ])
    assert report["covered"] == report["counts"]["屋面防水"] == 1
    assert report["unmatched"] == [1, 2, 3, 4, 5, 7]
    serialized = json.dumps(report, ensure_ascii=False)
    assert "内部样本" not in serialized and "尚未登记" not in serialized
