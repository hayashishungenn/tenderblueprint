"""C19/C20 标准目录全集校验：38 本 GB 550xx、图集/行标/手册构成与联动 API。"""

import json
import re

import pytest

from tenderblueprint.standards.catalog_full import (
    get_catalog_entry,
    list_catalog_entries,
    recommend_standards_for_calc,
    recommend_standards_for_taxonomy,
    search_catalog,
)


def _codes_550xx():
    return sorted({int(re.match(r"GB (550\d\d)", e["code"]).group(1)) for e in list_catalog_entries()
                   if re.match(r"GB 550\d\d", e["code"])})


def test_mandatory_38_complete():
    assert _codes_550xx() == list(range(55001, 55039))
    mand = [e for e in list_catalog_entries() if e["kind"] == "mandatory_general"]
    assert len(mand) == 38
    assert all(e["is_mandatory"] for e in mand)
    by_code = {e["code"]: e for e in mand}
    assert "供热" in by_code["GB 55010-2021"]["name"]
    assert "城市道路交通" in by_code["GB 55011-2021"]["name"]
    assert "生活垃圾" in by_code["GB 55012-2021"]["name"]
    assert "市容环卫" in by_code["GB 55013-2021"]["name"]
    assert "宿舍、旅馆" in by_code["GB 55025-2022"]["name"]
    assert "特殊设施" in by_code["GB 55028-2022"]["name"]
    assert "安全防范" in by_code["GB 55029-2022"]["name"]
    assert "城市轨道交通" in by_code["GB 55033-2022"]["name"]
    assert "城乡历史文化" in by_code["GB 55035-2023"]["name"]
    assert "消防设施" in by_code["GB 55036-2022"]["name"]
    assert by_code["GB 55022-2021"]["name"] == "既有建筑维护与改造通用规范"


def test_catalog_composition():
    entries = list_catalog_entries()
    assert len(entries) >= 360
    from collections import Counter
    kinds = Counter(e["kind"] for e in entries)
    assert kinds["atlas"] == 86, kinds
    assert kinds["mandatory_general"] == 38
    assert kinds["handbook"] == 12
    assert kinds["tsg_regulation"] == 3
    assert kinds["industry_standard"] == 49
    for e in entries:
        for f in ("code", "name", "kind", "discipline", "stage", "is_mandatory", "scope", "taxonomy_codes", "calc_ids"):
            assert f in e, e
        assert isinstance(e["taxonomy_codes"], list) and e["taxonomy_codes"], e
        assert isinstance(e["calc_ids"], list), e
    codes_mod = [re.match(r"(GB 550\d\d)", e["code"]).group(1) if re.match(r"GB 550\d\d", e["code"]) else e["code"]
                 for e in entries]
    assert len(codes_mod) == len(set(codes_mod)), "规范号去重失败（GB 550xx 年份变体须归一）"


def test_atlas_families():
    atlas = [e["code"] for e in list_catalog_entries() if e["kind"] == "atlas"]
    for prefix in ("R", "K", "S", "D", "X", "J", "G", "F"):
        assert any(c.startswith(prefix) for c in atlas), prefix
        assert any(c.startswith("GL") for c in atlas)
    assert "G101" in atlas


def test_search_and_get():
    rows = search_catalog(query="GB 55036")
    assert any(e["code"] == "GB 55036-2022" for e in rows)
    assert get_catalog_entry("GB 55036")["code"] == "GB 55036-2022"
    assert get_catalog_entry("GB 55036-2022")["kind"] == "mandatory_general"
    with pytest.raises(KeyError):
        get_catalog_entry("GB 99999")
    mand = search_catalog(kind="mandatory_general", mandatory_only=True)
    assert len(mand) == 38
    atlas = search_catalog(kind="atlas")
    assert len(atlas) == 86


def test_recommend_links():
    for calc_id in ("fire.sprinkler_hydraulics", "curtainwall.glass_silicone",
                    "municipal.pipe_jacking", "civil_defense.ventilation",
                    "industrial.machine_foundation", "power.industrial_pipe_wall"):
        rows = recommend_standards_for_calc(calc_id)
        assert rows, calc_id
        assert all(calc_id in e["calc_ids"] for e in rows)
    curtain = recommend_standards_for_taxonomy("GB50300-03-07")
    assert any(e["code"] == "JGJ 102" for e in curtain)
    fire = recommend_standards_for_taxonomy("GB50300-05-08")
    assert any(e["code"] == "GB 50084" for e in fire)
    with pytest.raises(KeyError):
        recommend_standards_for_taxonomy("未知节点")


def test_catalog_json_wheel_packaged():
    import tenderblueprint.standards.catalog_full as mod
    assert mod.DATA_DIR.joinpath("standards_catalog.json").is_file()
    pyproject = mod.DATA_DIR.parents[3].joinpath("pyproject.toml")
    if not pyproject.is_file():
        pytest.skip("wheel 路径不存在，跳过 pyproject 打包断言")
    text = pyproject.read_text(encoding="utf-8")
    assert "src/tenderblueprint/standards/data/*.json" in text
    doc = json.loads(mod.DATA_DIR.joinpath("standards_catalog.json").read_text(encoding="utf-8"))
    assert doc["format"] == "tenderblueprint-standards-catalog-full"


def test_all_taxonomy_codes_exist():
    # 硬断言 (i)：403 条目录所有 taxonomy_codes 均存在于 taxonomy.list_nodes()
    from tenderblueprint.standards.taxonomy import list_nodes
    valid = {n.code for n in list_nodes()}
    illegal = sorted({t for e in list_catalog_entries() for t in e["taxonomy_codes"] if t not in valid})
    assert illegal == [], f"非法 taxonomy_codes: {illegal}"


def test_registry_taxonomy_fully_symmetric():
    # 硬断言 (ii)：133 个计算器 registry.gb_codes 与 taxonomy.calc_ids 逐节点双向完全对称
    from tenderblueprint.engineering.calc.registry import list_calculators
    from tenderblueprint.standards.taxonomy import get_node
    rows = list_calculators()
    assert len(rows) == 136
    reg_ids = {r["calc_id"] for r in rows}
    for r in rows:
        for code in r["gb_codes"]:
            assert r["calc_id"] in get_node(code).calc_ids, f"{r['calc_id']} 未在节点 {code} 反向登记"
    by_id = {r["calc_id"]: r for r in rows}
    from tenderblueprint.standards.taxonomy import list_nodes
    for n in list_nodes():
        for cid in n.calc_ids:
            assert cid in reg_ids, f"节点 {n.code} 登记计算器 {cid} 未在 registry 注册"
            assert n.code in by_id[cid]["gb_codes"], f"节点 {n.code} 与 {cid} 的 gb_codes 非对称"
