"""S44 首批标准记录（严格照 standards.md 官方样本表登记）。

登记口径（docs/requirements/2026-12-13-s42-s48/standards.md，检索日期 2026-12-13）：
- 表中日期为实施日期 -> effective_date；发布日未在表中给出的一律 None（待核实），不补造。
- registration_kind="sample" 为样本表条目：全国 4 条（含征求意见稿隔离）、上海 3 条、
  江苏 3 条、浙江 4 条，共 14 条。
- registration_kind="predecessor" 为样本表明示的被替代/被局部废止旧版本登记，
  仅用于日期切换与条文失效判定；其实施日未在样本表给出时为 None 并标待核实。
- 未核实的技术数值一律不登记（clause value/unit 为 None，review_status=pending_review）。
- 浙江《建设工程监理工作标准》封面与内页公告编号前缀有差异：样本表未给出两种
  具体写法，故 code 登记为待核占位、document_status=pending_code_conflict，
  不补造编号；两种写法待主管部门资料复核后回填 alternate_codes。
"""

from __future__ import annotations

from .records import make_change, make_clause, make_version

_CHECKED = "2026-12-13"
_MOHURD = "住房和城乡建设部"
_SH_JW = "上海市住房和城乡建设管理委员会"
_JS_STD = "江苏省市场监督管理局（地方标准平台登记）"
_ZJ = "浙江省住房和城乡建设厅"

_MAND_UNRESOLVED = ["强制属性待核实"]


def _v(**kw) -> dict:
    kw.setdefault("checked_at", _CHECKED)
    return make_version(**kw)


# --- 全国（4 条样本） -------------------------------------------------------

_GB55032 = _v(
    code="GB 55032-2022",
    name="建筑与市政工程施工质量控制通用规范",
    issuer=_MOHURD,
    region="CN",
    mandatory_kind="mandatory",
    effective_date="2023-03-01",
    source_url="https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2022/art_17339_767714.html",
    disciplines=["质量控制", "质量验收"],
    summary="质量策划与检验国家层入口；公告列明 GB 50300-2013 第 5.0.8、6.0.6 条原强制性条文废止（见 partial_repeal 事件）。",
)
_GB55030 = _v(
    code="GB 55030-2022",
    name="建筑与市政工程防水通用规范",
    issuer=_MOHURD,
    region="CN",
    mandatory_kind="mandatory",
    effective_date="2023-04-01",
    source_url="https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2022/art_17339_768499.html",
    disciplines=["防水"],
    summary="屋面、地下及相关防水先区分部位与体系再查对应条文；公告本身不提供本项目材料厚度依据。",
)
_GB55034 = _v(
    code="GB 55034-2022",
    name="建筑与市政施工现场安全卫生与职业健康通用规范",
    issuer=_MOHURD,
    region="CN",
    mandatory_kind="mandatory",
    effective_date="2023-06-01",
    source_url="https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2024/art_17339_768953.html",
    disciplines=["安全卫生", "职业健康", "安全文明", "季节施工"],
    summary="安全文明、职业健康和季节施工的国家层入口；属地预警和停工复工条件另核。",
)
_DRAFT_NOTICE = _v(
    code="建筑施工组织设计标准（修订征求意见稿）征求意见通知",
    name="建筑施工组织设计标准（修订征求意见稿）",
    issuer=_MOHURD,
    region="CN",
    mandatory_kind="unknown",
    publish_date="2026-09-21",
    effective_date=None,
    source_url="https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2026/art_ed79d76a41be4186b755a263bebb46bc.html",
    document_status="draft_consultation",
    disciplines=["施工组织设计"],
    summary=(
        "仅登记为修订动态，始终隔离、不作现行引用。"
        "GB/T 50502-2009《建筑施工组织设计规范》作为待复核基线，另查正式替代公告，"
        "不按征求意见稿改写正式引用。"
    ),
    unresolved=["正式替代公告待核实", "基线 GB/T 50502-2009 现行状态待复核"],
)

# --- 上海（3 条样本） -------------------------------------------------------

_SH2008_2025 = _v(
    code="DG/TJ08-2008-2025",
    name="建筑地面工程施工标准",
    issuer=_SH_JW,
    region="SH",
    mandatory_kind="unknown",
    effective_date="2026-03-01",
    source_url="https://zjw.sh.gov.cn/jsgl/20251112/35275cc33093483c9fcd0d21658ccd59.html",
    disciplines=["地面工程", "地坪"],
    summary="自 2026-03-01 实施，同时废止 DG/TJ08-2008-2006；旧版段落命中时退回复核。",
    unresolved=list(_MAND_UNRESOLVED),
)
_SH2135_2025 = _v(
    code="DG/TJ08-2135-2025",
    name="建筑装饰装修工程施工标准",
    issuer=_SH_JW,
    region="SH",
    mandatory_kind="unknown",
    effective_date="2026-07-01",
    source_url="https://zjw.sh.gov.cn/jsgl/20260302/d0339b1539ea42bda4f488d94e2b73cc.html",
    disciplines=["装饰装修", "装修"],
    summary="自 2026-07-01 实施，同时废止 DG/TJ08-2135-2013；用于装修改造和装饰工序选册。",
    unresolved=list(_MAND_UNRESOLVED),
)
_SH113_2026 = _v(
    code="DG/TJ08-113-2026",
    name="建筑节能工程施工质量验收标准",
    issuer=_SH_JW,
    region="SH",
    mandatory_kind="unknown",
    effective_date="2027-04-01",
    source_url="https://zjw.sh.gov.cn/jsgl/20261113/8fbd55f7044240a58ceaca03d274ec1d.html",
    disciplines=["节能", "节能验收", "质量验收"],
    summary="计划于 2027-04-01 实施，届时 DG/TJ08-113-2017 同时废止；发布日与实施日分离，发布日期待核实。",
    unresolved=list(_MAND_UNRESOLVED) + ["计划实施，发布日期待核实"],
)

# --- 江苏（3 条样本，平台登记为推荐性） -------------------------------------

_JS5081 = _v(
    code="DB32/T 5081-2025",
    name="建筑防水工程技术规程",
    issuer=_JS_STD,
    region="JS",
    mandatory_kind="recommended",
    effective_date="2025-09-01",
    source_url="https://std.samr.gov.cn/db/search/stdDBDetailed?id=32F456E367356224E06397BE0A0AD733",
    disciplines=["防水"],
    summary="江苏屋面防水与 GB 55030 并列检索；平台未列替代信息时保留未知。",
    unresolved=["平台未列替代信息，替代关系待核实"],
)
_JS4301 = _v(
    code="DB32/T 4301-2022",
    name="装配式结构工程施工质量验收规程（修订）",
    issuer=_JS_STD,
    region="JS",
    mandatory_kind="recommended",
    effective_date="2022-08-07",
    source_url="https://std.samr.gov.cn/db/search/stdDBDetailed?id=E4384E750B224993E05397BE0A0AD8F2",
    disciplines=["装配式", "装配式结构"],
    summary="全部代替 DGJ32/J 184-2016；使用前先确认装配式结构范围。",
)
_JS4065 = _v(
    code="DB32/T 4065-2021",
    name="建筑幕墙工程技术标准",
    issuer=_JS_STD,
    region="JS",
    mandatory_kind="recommended",
    effective_date="2021-12-01",
    source_url="https://std.samr.gov.cn/db/search/stdDBDetailed?id=C959F6C11A06F1C0E05397BE0A0A3F73",
    disciplines=["幕墙", "采光顶", "金属屋面"],
    summary="核对民用建筑幕墙、采光顶、金属屋面适用范围。",
)

# --- 浙江（4 条样本） -------------------------------------------------------

_ZJ1344 = _v(
    code="DBJ33/T 1344-2025",
    name="装配式钢结构住宅工程施工质量验收标准",
    issuer=_ZJ,
    region="ZJ",
    mandatory_kind="unknown",
    effective_date="2025-07-01",
    source_url="https://zjjcmspublic.oss-cn-hangzhou-zwynet-d01-a.internet.cloud.zj.gov.cn/jcms_files/jcms1/web3162/site/attach/0/f59bd4405be244eeacb5311d7dbdd758.pdf",
    disciplines=["装配式钢结构住宅", "装配式钢结构", "钢结构住宅质量验收"],
    applicable_uses=["住宅"],
    summary="按第 1.0.2 条核新建、主体钢结构、多层或高层住宅等条件；既有厂房改造不凭钢结构关键词命中。",
    unresolved=list(_MAND_UNRESOLVED),
)
_ZJ1101 = _v(
    code="DBJ33/T 1101-2022",
    name="保障性住房建设标准",
    issuer=_ZJ,
    region="ZJ",
    mandatory_kind="unknown",
    effective_date="2022-10-01",
    source_url="https://zjjcmspublic.oss-cn-hangzhou-zwynet-d01-a.internet.cloud.zj.gov.cn/jcms_files/jcms1/web3611/site/attach/0/e574fa51bc004b7c9940bfd226aac38e.pdf",
    disciplines=["保障性住房", "保障房"],
    applicable_uses=["保障性住房"],
    # 编号前缀由 DB33/T 变更为 DBJ33/T，同系列归组以旧基号为准
    family="DB33/T 1101",
    summary="原 DB33/T 1101-2014 同时废止；第 5.0.3、5.0.5 条为保障房质量问题控制与装修样板间核查入口。",
    unresolved=list(_MAND_UNRESOLVED),
)
_ZJ841 = _v(
    code="DB33/T 841-2023",
    name="桥梁钢结构防腐蚀工程施工工艺及质量验收规范",
    issuer=_ZJ,
    region="ZJ",
    mandatory_kind="unknown",
    effective_date="2023-08-22",
    source_url="https://std.samr.gov.cn/db/search/stdDBDetailedCNF?id=0524E3635F1E6F7CE06397BE0A0A9430",
    disciplines=["桥梁钢结构防腐蚀", "桥梁防腐蚀"],
    applicable_uses=["桥梁"],
    summary="全部代替 2011 版；作为桥梁专业依据与房建误用反例（房建不得套用）。",
    unresolved=list(_MAND_UNRESOLVED) + ["2011 版编号待核实"],
)
_ZJ_SUPERVISION = _v(
    code="编号待核实（《建设工程监理工作标准》封面与内页公告前缀冲突）",
    name="建设工程监理工作标准",
    issuer=_ZJ,
    region="ZJ",
    mandatory_kind="unknown",
    effective_date=None,
    source_url="https://zjjcmspublic.oss-cn-hangzhou-zwynet-d01-a.internet.cloud.zj.gov.cn/jcms_files/jcms1/web3162/site/attach/0/b882d3737b5e448785dfd55641f211a2.pdf",
    document_status="pending_code_conflict",
    disciplines=["监理"],
    summary="封面与内页公告所列编号前缀有差异，两种写法待主管部门资料复核后再引用；仅处理与施工报审有关的接口。",
    unresolved=["编号前缀冲突，两种写法待核", "实施日期待核实"],
)

SAMPLE_VERSIONS: list[dict] = [
    _GB55032, _GB55030, _GB55034, _DRAFT_NOTICE,
    _SH2008_2025, _SH2135_2025, _SH113_2026,
    _JS5081, _JS4301, _JS4065,
    _ZJ1344, _ZJ1101, _ZJ841, _ZJ_SUPERVISION,
]

_by_code = {v["code"]: v for v in SAMPLE_VERSIONS}


def _pred(code: str, name: str, region: str, expiry: str, **kw) -> dict:
    base = dict(
        code=code, name=name, issuer=kw.pop("issuer", _ZJ), region=region,
        mandatory_kind="unknown", effective_date=None, expiry_date=expiry,
        checked_at=_CHECKED, registration_kind="predecessor",
        unresolved=["实施日期待核实（样本表仅给出废止/替代时点）", "强制属性待核实"],
    )
    base.update(kw)
    return make_version(**base)


PREDECESSOR_VERSIONS: list[dict] = [
    _pred(
        "GB 50300-2013", "建筑工程施工质量验收统一标准（名称待复核）", "CN", "",
        issuer=_MOHURD,
    ),
    _pred("DG/TJ08-2008-2006", "建筑地面工程施工标准（2006 版）", "SH", "2026-03-01", issuer=_SH_JW, disciplines=["地面工程", "地坪"]),
    _pred("DG/TJ08-2135-2013", "建筑装饰装修工程施工标准（2013 版）", "SH", "2026-07-01", issuer=_SH_JW, disciplines=["装饰装修", "装修"]),
    _pred("DG/TJ08-113-2017", "建筑节能工程施工质量验收标准（2017 版）", "SH", "2027-04-01", issuer=_SH_JW, disciplines=["节能", "节能验收", "质量验收"]),
    _pred("DGJ32/J 184-2016", "装配式结构工程施工质量验收规程（2016 版）", "JS", "2022-08-07", issuer=_JS_STD, disciplines=["装配式", "装配式结构"], family="DB32/T 4301"),
    _pred("DB33/T 1101-2014", "保障性住房建设标准（2014 版）", "ZJ", "2022-10-01", disciplines=["保障性住房", "保障房"], applicable_uses=["保障性住房"]),
]
# GB 50300-2013 无整本失效日（仅部分条文废止），单独修正：
PREDECESSOR_VERSIONS[0]["expiry_date"] = None
PREDECESSOR_VERSIONS[0]["summary"] = "仅登记：GB 55032-2022 公告废止其第 5.0.8、6.0.6 条；整本效力另查，未废止条文分别处理。"
PREDECESSOR_VERSIONS[0]["disciplines"] = ["质量验收"]

ALL_VERSIONS: list[dict] = SAMPLE_VERSIONS + PREDECESSOR_VERSIONS

# --- 变更事件 ---------------------------------------------------------------

CHANGES: list[dict] = [
    make_change(
        event_type="partial_repeal",
        new_code="GB 55032-2022",
        old_code="GB 50300-2013",
        affected_clauses=["5.0.8", "6.0.6"],
        effective_date="2023-03-01",
        announcement_url=_GB55032["source_url"],
        note="GB 55032-2022 公告列明 GB 50300-2013 第 5.0.8、6.0.6 条原强制性条文废止；测试精确到条，整本效力另查。",
    ),
    make_change(
        event_type="replace",
        new_code="DG/TJ08-2008-2025",
        old_code="DG/TJ08-2008-2006",
        effective_date="2026-03-01",
        announcement_url=_SH2008_2025["source_url"],
        note="DG/TJ08-2008-2025 自 2026-03-01 实施，同时废止 DG/TJ08-2008-2006。",
    ),
    make_change(
        event_type="replace",
        new_code="DG/TJ08-2135-2025",
        old_code="DG/TJ08-2135-2013",
        effective_date="2026-07-01",
        announcement_url=_SH2135_2025["source_url"],
        note="DG/TJ08-2135-2025 自 2026-07-01 实施，同时废止 DG/TJ08-2135-2013。",
    ),
    make_change(
        event_type="replace",
        new_code="DG/TJ08-113-2026",
        old_code="DG/TJ08-113-2017",
        effective_date="2027-04-01",
        announcement_url=_SH113_2026["source_url"],
        note="DG/TJ08-113-2026 计划于 2027-04-01 实施，届时 DG/TJ08-113-2017 同时废止（发布/实施分离）。",
    ),
    make_change(
        event_type="replace",
        new_code="DB32/T 4301-2022",
        old_code="DGJ32/J 184-2016",
        effective_date="2022-08-07",
        announcement_url=_JS4301["source_url"],
        note="DB32/T 4301-2022 全部代替 DGJ32/J 184-2016。",
    ),
    make_change(
        event_type="replace",
        new_code="DBJ33/T 1101-2022",
        old_code="DB33/T 1101-2014",
        effective_date="2022-10-01",
        announcement_url=_ZJ1101["source_url"],
        note="DBJ33/T 1101-2022 实施，原 DB33/T 1101-2014 同时废止。",
    ),
    make_change(
        event_type="replace",
        new_code="DB33/T 841-2023",
        old_code="DB33/T 841（2011 版，编号待核）",
        effective_date="2023-08-22",
        announcement_url=_ZJ841["source_url"],
        note="DB33/T 841-2023 全部代替 2011 版；2011 版具体编号样本表未给出，待核实，不补造。",
    ),
]

# --- 条文证据 ---------------------------------------------------------------

CLAUSES: list[dict] = [
    make_clause(
        standard=_ZJ1344,
        clause_no="1.0.2",
        discipline="装配式钢结构住宅",
        process="装配式钢结构住宅施工质量验收",
        project_types=["住宅"],
        include_conditions={
            "building_use": "住宅",
            "structure": "钢结构",
            "construction_type": "新建",
            "floors": ["多层", "高层"],
        },
        excerpt_summary="第 1.0.2 条适用范围摘要：新建、主体钢结构、多层或高层住宅等条件（原文页码待核）。",
    ),
    make_clause(
        standard=_ZJ1101,
        clause_no="5.0.3",
        discipline="保障性住房",
        process="保障房质量问题控制专项方案",
        project_types=["保障性住房"],
        include_conditions={"building_use": "保障性住房"},
        excerpt_summary="第 5.0.3 条核查入口摘要：保障房质量问题控制专项方案（原文页码待核）。",
    ),
    make_clause(
        standard=_ZJ1101,
        clause_no="5.0.5",
        discipline="保障性住房",
        process="装修样板间确认",
        project_types=["保障性住房"],
        include_conditions={"building_use": "保障性住房"},
        excerpt_summary="第 5.0.5 条核查入口摘要：装修样板间确认（原文页码待核）。",
    ),
]


def load_seed_records() -> dict:
    """返回首批全部记录（样本条目 + 前任版本 + 变更事件 + 条文证据）的副本。"""
    import copy

    return {
        "versions": copy.deepcopy(ALL_VERSIONS),
        "changes": copy.deepcopy(CHANGES),
        "clauses": copy.deepcopy(CLAUSES),
    }


def sample_versions() -> list[dict]:
    """仅样本表 14 条（全国 4 / 上海 3 / 江苏 3 / 浙江 4）。"""
    import copy

    return copy.deepcopy(SAMPLE_VERSIONS)


__all__ = [
    "ALL_VERSIONS",
    "CHANGES",
    "CLAUSES",
    "PREDECESSOR_VERSIONS",
    "SAMPLE_VERSIONS",
    "load_seed_records",
    "sample_versions",
]
