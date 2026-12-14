"""C1 国标分类：完整性、42 单元无遗漏映射、危大筛选、覆盖报告、Schema。"""
import pytest

from tenderblueprint.distill.catalog_coverage import UNIT_DEFS
from tenderblueprint.schema import validate_document
from tenderblueprint.standards.taxonomy import (
    build_gb_coverage_report,
    classify_topics_gb,
    get_node,
    get_taxonomy_tree,
    list_nodes,
    map_legacy_unit_to_gb,
)


def test_taxonomy_roots_and_nodes():
    tree = get_taxonomy_tree()
    roots = {n["code"] for n in tree}
    for code in ("ORG", "GB50300-01", "GB50300-10", "IND-POWER", "IND-AUTO", "WD-01", "WD-08"):
        assert code in roots
    assert len(list_nodes()) >= 60


def test_gb50300_ten_divisions():
    for i in range(1, 11):
        node = get_node(f"GB50300-{i:02d}")
        assert node.standard_ref == "GB 50300-2013"


def test_all_legacy_units_mapped():
    names = [u[1] for u in UNIT_DEFS]
    assert len(names) == 42
    for name in names:
        code = map_legacy_unit_to_gb(name)
        assert get_node(code) is not None


def test_hazardous_filter():
    hz = list_nodes(hazardous_only=True)
    codes = {n.code for n in hz}
    assert {"WD-01", "WD-02", "WD-03", "WD-04", "WD-08"} <= codes
    assert all(n.is_hazardous for n in hz)


def test_coverage_report_and_classify():
    rep = build_gb_coverage_report([{"module_id": "m1", "topics": ["屋面防水"]}])
    assert rep["node_count"] >= 60
    assert rep["legacy_map_size"] >= 42
    hits = classify_topics_gb(["屋面防水", "脚手架"])
    codes = {h["code"] for h in hits}
    assert codes


def test_schema_node():
    node = get_node("WD-04").to_dict()
    assert validate_document(node, "gb_taxonomy") == []


def test_unknown_legacy_rejected():
    with pytest.raises(KeyError):
        map_legacy_unit_to_gb("不存在的单元XYZ")
