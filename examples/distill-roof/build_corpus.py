"""S23a 屋面防水试点：合成历史语料生成与「语料 → 蒸馏 → 样稿」全链路。

本脚本只处理合成数据：用 python-docx 生成 A–D 四份合成历史 DOCX 与
招标甲/乙两份 JSON（输出到被 gitignore 的 ``.research-cache/distill-roof/
source/``，二进制生成物不提交），再用 S22b ``extract_structure`` 按真实
结构定位回查源段，复用 S23a ``distill.modules`` 的既有 API 完成归并、
参数化、状态流转与工作区输出，最后用模块＋招标甲输入生成文字型样稿
``examples/distill-roof/document/``（``templates/document`` 的逐字副本
＋相对引用章节文件，与 ``build --mode document`` 的章节形态兼容）。

手工金标准（保留句、旧专有值、禁止入正文的雨季/涂料句）在本文件顶部
常量中写死，不由运行结果反向生成；``tests/test_s23_roof_pilot.py`` 以
独立字面量复核同一组期望。源 DOCX 的段落号定位来自真实提取结果（非
预填行号），匿名来源 ID 由内容哈希派生，发布文件不带绝对路径。

用法（在仓库根执行）::

    uv run --all-extras python examples/distill-roof/build_corpus.py

可选参数 ``--source-dir/--expected-dir/--document-dir`` 改输出位置
（测试使用临时目录，不覆盖已提交的 ``expected/`` 与 ``document/``）。
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from tenderblueprint.distill import extract_structure  # noqa: E402
from tenderblueprint.distill.modules import (  # noqa: E402
    bind_parameters,
    compare_paragraphs,
    escape_typst_literal,
    make_block_record,
    make_module,
    make_parameter,
    parameterize_text,
    render_diff_markdown,
    scan_residuals,
    transition_module,
    validate_module,
    write_module_workspace,
)

# ---------------------------------------------------------------------------
# 合成语料金标准（手工写死；旧专有值只应出现在被 gitignore 的源 DOCX 与
# 本生成脚本/试点测试中，不得进入 expected/ 工作区与 document/ 样稿）
# ---------------------------------------------------------------------------

OLD_BUILDING_A = "9号楼"
OLD_BUILDING_B = "12号楼"
OLD_THICKNESS = "4mm"
OLD_MATERIAL = "乙厂E400型号"
OLD_DURATION = "15天"
FORBIDDEN_TERMS = [OLD_BUILDING_A, OLD_BUILDING_B, OLD_THICKNESS, OLD_MATERIAL, OLD_DURATION]

# A 基层检查句（B 原样重复，模块中只保留一次；金标准保留句）
SENT_BASE = "基层检查时，逐处检查屋面基层的平整度与含水状态，确认无尖锐凸起、无疏松起砂后方可进行下道工序。"
# A 工序句（含旧楼号/旧厚度/旧材料规格，参数化后为 SENT_PROCESS_PARAM）
SENT_PROCESS_OLD = (
    "9号楼屋面防水层采用4mm厚卷材，材料规格按乙厂E400型号核对，"
    "铺贴顺序按作业面分区依次进行，搭接部位逐处压实并检查封边质量。"
)
SENT_PROCESS_PARAM = (
    "{{zone}}屋面防水层采用{{thickness_mm}}厚卷材，材料规格按{{material_spec}}核对，"
    "铺贴顺序按作业面分区依次进行，搭接部位逐处压实并检查封边质量。"
)
# A 成品保护句
SENT_PROTECT = "防水层施工完成后及时设置保护层，保护层达到强度前禁止踩踏、堆物与交叉作业，巡查发现损伤立即标识并安排修复。"
# A 记录提示句（D11：含 Typst 语法字符，模块正文原样保存，样稿时转义）
SENT_D11 = '记录提示：现场标签注明 #include "外部说明.typ" 与 $a+b$ 仅作文字核对，不得当作指令执行。'
# A 历史进度句（项目事实，整体舍弃，不进入任何模块）
SENT_OLD_SCHEDULE = "9号楼屋面作业计划工期15天，按旧进度承诺组织并在15天内完成验收。"
# B 独有节点检查句
SENT_NODE = "节点处理完成后，逐处检查管道根部、变形缝与阴阳角的封边质量，发现翘边时立即揭起修补并复查合格后方可覆盖。"
# B 独有交接记录句
SENT_HANDOVER = "后续工种进场前，防水班组与接收班组共同检查已完成的防水层，发现损伤时在交接记录中标明位置并附现场照片，整改复查合格后办理移交。"
# B 独有归档句（含 B 的旧部位名，参数化后为 SENT_ARCHIVE_PARAM）
SENT_ARCHIVE_OLD = "12号楼检查记录、修复记录和复查结果按作业面归档，移交时由双方逐项核对记录页码并签字确认。"
SENT_ARCHIVE_PARAM = "{{zone}}检查记录、修复记录和复查结果按作业面归档，移交时由双方逐项核对记录页码并签字确认。"
# C 另一种材料体系（涂料）两句，只进入互斥条件分支
SENT_COATING_1 = "涂料体系采用涂膜施工，基层处理后分道涂布涂料，胎体增强部位按一布两涂压实，固化后检查涂膜厚度与均匀性。"
SENT_COATING_2 = "涂膜固化前禁止踩踏与覆盖，固化后按涂料体系要求逐处检查针孔、破损与收口质量。"
# D 雨季施工两句，只进入季节模块，不混入屋面模块
SENT_RAIN_1 = "雨季施工时，作业面及时遮盖并组织排水，雨后复查基层干燥状态与已完成防水层质量，复查合格后方可恢复施工。"
SENT_RAIN_2 = "雷雨大风时停止室外铺贴作业，现场材料垫高存放并逐项检查防潮状态，积水排除后重新核对作业面条件。"

# 合成历史稿结构：(样式, 文本)；样式 h1/h2/p，段落顺序即 DOCX body 顺序。
HISTORY_DOCS: list[dict] = [
    {
        "key": "A",
        "filename": "synthetic-history-a.docx",
        "entries": [
            ("h1", "屋面防水施工"),
            ("h2", "基层与工序"),
            ("p", SENT_BASE),
            ("p", SENT_PROCESS_OLD),
            ("h2", "节点与成品保护"),
            ("p", SENT_PROTECT),
            ("p", SENT_D11),
            ("p", SENT_OLD_SCHEDULE),
        ],
    },
    {
        "key": "B",
        "filename": "synthetic-history-b.docx",
        "entries": [
            ("h1", "屋面防水施工"),
            ("h2", "基层与节点检查"),
            ("p", SENT_BASE),
            ("p", SENT_NODE),
            ("p", SENT_HANDOVER),
            ("p", SENT_ARCHIVE_OLD),
        ],
    },
    {
        "key": "C",
        "filename": "synthetic-history-c.docx",
        "entries": [
            ("h1", "屋面防水施工（涂料体系）"),
            ("p", SENT_COATING_1),
            ("p", SENT_COATING_2),
        ],
    },
    {
        "key": "D",
        "filename": "synthetic-rainy-season-d.docx",
        "entries": [
            ("h1", "雨季施工措施"),
            ("p", SENT_RAIN_1),
            ("p", SENT_RAIN_2),
        ],
    },
]

# 合成招标输入（只在内存与被 gitignore 的 source/ 中以 JSON 落盘）。
# 招标甲：要求屋面防水、节点处理与成品保护，指定章节标题与页限；
# 材料体系为卷材，作业区域由本次输入绑定，厚度/材料规格缺失（待核）。
TENDER_A: dict = {
    "tender_id": "synthetic-tender-a",
    "synthetic": True,
    "chapter_title": "屋面防水施工方法",
    "page_limit": 6,
    "required_topics": ["屋面防水", "节点处理", "成品保护"],
    "material_system": "卷材",
    "conditions": ["涉及屋面防水", "材料体系为卷材", "存在后续交叉作业"],
    "parameters": {"zone": "合成招标甲主楼区域"},
}
# 招标乙：更换部位与材料体系（涂料），并增加雨季施工条件（仅选材验证，
# 本批不为乙生成样稿；乙的选材结果应在差异/验收口径中互斥于甲的主工法）。
TENDER_B: dict = {
    "tender_id": "synthetic-tender-b",
    "synthetic": True,
    "chapter_title": "屋面防水施工方法",
    "page_limit": 6,
    "required_topics": ["屋面防水", "节点处理", "成品保护", "雨季施工"],
    "material_system": "涂料",
    "conditions": ["涉及屋面防水", "材料体系为涂料", "雨季施工条件"],
    "parameters": {"zone": "合成招标乙裙房屋面区域", "material_spec": "合成涂料规格（招标乙给定）"},
}


def _write_docx(path: Path, entries: list[tuple[str, str]]) -> None:
    """生成一份合成历史 DOCX（标题样式保证 S22b 标题树可定位）。"""
    try:
        import docx
    except ImportError as exc:  # pragma: no cover - 环境缺可选依赖
        raise RuntimeError("缺少 python-docx，请用 uv run --all-extras 运行本脚本") from exc
    document = docx.Document()
    for style, text in entries:
        if style == "h1":
            document.add_heading(text, level=1)
        elif style == "h2":
            document.add_heading(text, level=2)
        else:
            document.add_paragraph(text)
    document.core_properties.title = "合成试点历史稿"
    document.core_properties.author = ""
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def build_corpus(source_dir: Path | str) -> dict:
    """生成 A–D 合成 DOCX 与招标甲/乙 JSON，返回落盘路径映射。"""
    root = Path(source_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for doc in HISTORY_DOCS:
        target = root / doc["filename"]
        _write_docx(target, doc["entries"])
        paths[doc["key"]] = target
    for name, tender in (("tender-a.json", TENDER_A), ("tender-b.json", TENDER_B)):
        target = root / name
        target.write_text(
            json.dumps(tender, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        paths[name] = target
    return {"source_dir": root, "paths": paths}


def _find_paragraph(extraction: dict, text: str, *, source_key: str) -> dict:
    """在提取结果中按原文回查段落块（真实结构定位，非预填行号）。"""
    matches = [
        b for b in extraction.get("blocks") or []
        if b.get("kind") == "paragraph" and (b.get("text") or "").strip() == text.strip()
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"合成稿 {source_key} 中段落回查应唯一命中，实际 {len(matches)} 条: {text[:30]}"
        )
    return matches[0]


def _source_ref(extraction: dict, text: str, *, source_key: str) -> dict:
    block = _find_paragraph(extraction, text, source_key=source_key)
    return {"source_id": extraction["source_id"], "locator": dict(block["locator"])}


def _to_reusable(module: dict, block_texts: dict) -> dict:
    """走 candidate → pending → reusable（仅作草稿素材，见 ADR-0045）。

    进入 reusable 必须带正文全集核对占位符↔参数登记（复审 P1-1 闸门）。
    """
    pending = transition_module(module, "pending", reason="合成试点：进入待核复核")
    return transition_module(
        pending, "reusable", block_texts=block_texts,
        reason="合成试点：校验与来源映射复核通过，仅作草稿素材",
    )


def distill_corpus(source_dir: Path | str) -> dict:
    """提取 A–D 并蒸馏为屋面主模块、涂料互斥分支与雨季季节模块。

    返回内存结果供 ``write_expected``/``build_document`` 与测试复用；
    其中提取记录含本机路径，只用于定位回查，绝不写入发布文件。
    """
    root = Path(source_dir).expanduser().resolve()
    filenames = {d["key"]: d["filename"] for d in HISTORY_DOCS}
    extractions: dict[str, dict] = {}
    for key in ("A", "B", "C", "D"):
        extraction = extract_structure(root / filenames[key], root=root)
        if extraction.get("status") != "ok":
            raise RuntimeError(f"合成稿 {key} 结构提取未成功: status={extraction.get('status')}")
        extractions[key] = extraction

    # B 的基层段与 A 完全重复：先以 compare_paragraphs 证明可去重，再合并来源。
    a_base_text = _find_paragraph(extractions["A"], SENT_BASE, source_key="A")["text"].strip()
    b_base_text = _find_paragraph(extractions["B"], SENT_BASE, source_key="B")["text"].strip()
    duplicate_comparison = compare_paragraphs(a_base_text, b_base_text)
    if not duplicate_comparison["exact_equal"]:
        raise RuntimeError("A/B 基层段未被证明为完全重复，拒绝去重合并")

    # 历史进度句只做定位与舍弃登记（整体不入模块），并校验其真实存在于 A。
    _find_paragraph(extractions["A"], SENT_OLD_SCHEDULE, source_key="A")

    process_param, _ = parameterize_text(
        SENT_PROCESS_OLD,
        [(OLD_BUILDING_A, "zone"), (OLD_THICKNESS, "thickness_mm"), (OLD_MATERIAL, "material_spec")],
    )
    if process_param != SENT_PROCESS_PARAM:
        raise RuntimeError("A 工序句参数化结果与手工金标准不一致")
    archive_param, _ = parameterize_text(SENT_ARCHIVE_OLD, [(OLD_BUILDING_B, "zone")])
    if archive_param != SENT_ARCHIVE_PARAM:
        raise RuntimeError("B 归档句参数化结果与手工金标准不一致")

    ref = lambda key, text: _source_ref(extractions[key], text, source_key=key)  # noqa: E731

    main_candidate = make_module(
            "roof.waterproof",
            topics=["屋面", "防水", "成品保护"],
            requires=["涉及屋面防水", "材料体系为卷材", "存在后续交叉作业"],
            excludes=["仅供货", "材料体系为涂料"],
            parameters=[
                make_parameter("zone", type="text", source="drawing", label="作业区域"),
                make_parameter("thickness_mm", type="length", source="drawing", label="防水层厚度", unit="mm"),
                make_parameter("material_spec", type="text", source="tender", label="材料规格"),
            ],
            blocks=[
                make_block_record(
                    "b01", "retained", [ref("A", SENT_BASE), ref("B", SENT_BASE)],
                    reason="A/B 基层段规范化哈希相同，去重保留一次，来源合并登记",
                ),
                make_block_record(
                    "b02", "parameterized", [ref("A", SENT_PROCESS_OLD)],
                    reason="旧楼号、旧厚度与旧材料规格改为参数，缺值进待核清单",
                ),
                make_block_record(
                    "b03", "merged", [ref("B", SENT_NODE)],
                    reason="B 独有节点检查，施工顺序位于工序后，前提与主工法一致，并入主模块",
                ),
                make_block_record(
                    "b04", "retained", [ref("B", SENT_HANDOVER)],
                    reason="B 独有交接记录，保留原句并入主模块",
                ),
                make_block_record(
                    "b05", "retained", [ref("A", SENT_PROTECT)],
                    reason="A 成品保护原句保留，满足招标甲成品保护要求",
                ),
                make_block_record(
                    "b06", "parameterized", [ref("B", SENT_ARCHIVE_OLD)],
                    reason="B 独有归档要求并入主模块，旧部位名改为作业区域参数",
                ),
                make_block_record(
                    "b07", "retained", [ref("A", SENT_D11)],
                    reason="历史记录提示原样保留在模块正文，生成 Typst 样稿时按普通文本转义",
                ),
            ],
            visual={"layout": "continuous", "blocks": ["b01", "b02", "b03", "b04", "b05", "b06", "b07"]},
            review={"status": "draft_checked"},
        )
    main_texts = {
        "b01": SENT_BASE,
        "b02": SENT_PROCESS_PARAM,
        "b03": SENT_NODE,
        "b04": SENT_HANDOVER,
        "b05": SENT_PROTECT,
        "b06": SENT_ARCHIVE_PARAM,
        "b07": SENT_D11,
    }
    main_module = _to_reusable(main_candidate, main_texts)

    branch_candidate = make_module(
            "roof.waterproof.coating",
            topics=["屋面", "防水", "涂料"],
            requires=["材料体系为涂料"],
            excludes=["材料体系为卷材", "仅供货"],
            blocks=[
                make_block_record(
                    "b01", "retained", [ref("C", SENT_COATING_1)],
                    reason="C 为另一材料体系，另存互斥条件分支，不拼入卷材主模块",
                ),
                make_block_record(
                    "b02", "retained", [ref("C", SENT_COATING_2)],
                    reason="C 涂料固化与检查要求随分支保存，与主工法互斥选择",
                ),
            ],
            visual={"layout": "continuous", "blocks": ["b01", "b02"]},
            review={"status": "draft_checked"},
            branch_of="roof.waterproof",
            mutually_exclusive_with=["roof.waterproof"],
        )
    branch_texts = {"b01": SENT_COATING_1, "b02": SENT_COATING_2}
    branch_module = _to_reusable(branch_candidate, branch_texts)

    rain_candidate = make_module(
            "seasonal.rainy",
            topics=["雨季施工", "季节措施"],
            requires=["雨季施工条件"],
            excludes=[],
            blocks=[
                make_block_record(
                    "b01", "retained", [ref("D", SENT_RAIN_1)],
                    reason="D 为雨季条件内容，另存季节模块，不混入屋面主模块",
                ),
                make_block_record(
                    "b02", "retained", [ref("D", SENT_RAIN_2)],
                    reason="D 雨季停工与材料存放要求随季节模块保存",
                ),
            ],
            visual={"layout": "continuous", "blocks": ["b01", "b02"]},
            review={"status": "draft_checked"},
        )
    rain_texts = {"b01": SENT_RAIN_1, "b02": SENT_RAIN_2}
    rain_module = _to_reusable(rain_candidate, rain_texts)

    modules = [main_module, branch_module, rain_module]
    texts_by_module = {
        "roof.waterproof": main_texts,
        "roof.waterproof.coating": branch_texts,
        "seasonal.rainy": rain_texts,
    }
    for module in modules:
        errors = validate_module(module, texts_by_module[module["module_id"]])
        if errors:
            raise RuntimeError(f"模块 {module['module_id']} 校验失败: {errors}")
        for text in texts_by_module[module["module_id"]].values():
            hits = scan_residuals(text, forbidden_terms=FORBIDDEN_TERMS)
            if hits:
                raise RuntimeError(f"模块 {module['module_id']} 正文残留旧值: {hits}")

    def _entry(block_id, module_id, origin, decision, refs, module_text, reason):
        return {
            "block_id": block_id,
            "module_id": module_id,
            "origin": origin,
            "decision": decision,
            "sources": refs,
            "module_text": module_text,
            "reason": reason,
        }

    diff_entries = [
        _entry("b01", "roof.waterproof", "retained", "保留一次", [ref("A", SENT_BASE), ref("B", SENT_BASE)],
               SENT_BASE, "A/B 基层段完全重复，B 重复段只保留一次，来源合并登记"),
        _entry("b01（B重复段）", "roof.waterproof", "retained", "舍弃重复", [ref("B", SENT_BASE)],
               "（与 b01 相同，模块正文不重复写入）", "B 与 A 基层段规范化哈希相同，不另存副本"),
        _entry("b02", "roof.waterproof", "parameterized", "参数化保留", [ref("A", SENT_PROCESS_OLD)],
               SENT_PROCESS_PARAM, "旧楼号、旧厚度、旧材料规格改为参数；厚度与材料规格缺本次输入时进待核清单"),
        _entry("b03", "roof.waterproof", "merged", "并入", [ref("B", SENT_NODE)],
               SENT_NODE, "B 独有节点检查，按施工顺序并入主模块"),
        _entry("b04", "roof.waterproof", "retained", "保留", [ref("B", SENT_HANDOVER)],
               SENT_HANDOVER, "B 独有交接记录原句保留"),
        _entry("b05", "roof.waterproof", "retained", "保留", [ref("A", SENT_PROTECT)],
               SENT_PROTECT, "A 成品保护原句保留"),
        _entry("b06", "roof.waterproof", "parameterized", "参数化并入", [ref("B", SENT_ARCHIVE_OLD)],
               SENT_ARCHIVE_PARAM, "B 独有归档要求并入，旧部位名改为作业区域参数"),
        _entry("b07", "roof.waterproof", "retained", "保留", [ref("A", SENT_D11)],
               SENT_D11, "含 Typst 语法字符的历史文本，模块正文原样保存，样稿生成时转义（D11）"),
        _entry("a-schedule", "—", "pending", "舍弃（历史项目事实）", [ref("A", SENT_OLD_SCHEDULE)],
               "（不进入任何模块正文）", "含旧工期与进度承诺的历史进度句整体舍弃，不做默认值"),
        _entry("b01", "roof.waterproof.coating", "retained", "另存条件分支", [ref("C", SENT_COATING_1)],
               SENT_COATING_1, "另一材料体系与卷材主工法互斥，另存条件分支，不得拼入主模块"),
        _entry("b02", "roof.waterproof.coating", "retained", "另存条件分支", [ref("C", SENT_COATING_2)],
               SENT_COATING_2, "涂料固化与检查要求随互斥分支保存"),
        _entry("b01", "seasonal.rainy", "retained", "另存季节模块（未混入屋面）", [ref("D", SENT_RAIN_1)],
               SENT_RAIN_1, "雨季条件内容另存季节模块，招标甲无雨季条件时不进入样稿"),
        _entry("b02", "seasonal.rainy", "retained", "另存季节模块（未混入屋面）", [ref("D", SENT_RAIN_2)],
               SENT_RAIN_2, "雨季停工与防潮要求随季节模块保存"),
    ]

    provenance = {
        "synthetic": True,
        "note": "合成历史语料匿名来源；只带来源 ID、哈希与段落定位，不含源文件路径",
        "sources": [
            {
                "source_key": key,
                "source_id": extractions[key]["source_id"],
                "sha256": extractions[key]["source"]["sha256"],
                "format": "docx",
                "paragraphs": extractions[key]["summary"]["paragraphs"],
            }
            for key in ("A", "B", "C", "D")
        ],
        "decisions": [
            {
                "block_id": e["block_id"],
                "module_id": e["module_id"],
                "decision": e["decision"],
                "reason": e["reason"],
                "source_ids": [s["source_id"] for s in e["sources"]],
            }
            for e in diff_entries
        ],
    }
    blob = json.dumps({"provenance": provenance, "diff": diff_entries}, ensure_ascii=False)
    leaked = [term for term in FORBIDDEN_TERMS if term in blob]
    if leaked:
        raise RuntimeError(f"发布元数据出现旧专有值，已阻断写入: {leaked}")

    return {
        "modules": modules,
        "module_by_id": {m["module_id"]: m for m in modules},
        "texts_by_module": texts_by_module,
        "provenance": provenance,
        "diff_entries": diff_entries,
        "duplicate_comparison": duplicate_comparison,
        "source_ids": {key: extractions[key]["source_id"] for key in ("A", "B", "C", "D")},
        "tender_a": copy.deepcopy(TENDER_A),
        "tender_b": copy.deepcopy(TENDER_B),
    }


def write_expected(expected_dir: Path | str, result: dict) -> dict:
    """写已提交的 sanitized 模块工作区（expected/）与差异表。"""
    root = Path(expected_dir).expanduser().resolve()
    catalog = write_module_workspace(
        result["modules"], result["texts_by_module"], root,
        provenance=result["provenance"], forbidden_terms=FORBIDDEN_TERMS,
    )
    (root / "difference-table.md").write_text(
        render_diff_markdown(result["diff_entries"]), encoding="utf-8", newline="\n"
    )
    return catalog


def render_document_chapter(result: dict) -> tuple[str, dict]:
    """用主模块＋招标甲参数生成章节 .typ 文本（全部历史文本经 D11 转义）。"""
    main = result["module_by_id"]["roof.waterproof"]
    bound = bind_parameters(
        main, result["texts_by_module"]["roof.waterproof"], result["tender_a"]["parameters"]
    )
    texts = bound["texts"]
    esc = escape_typst_literal
    lines: list[str] = [
        "// 合成试点样稿章节：由 build_corpus.py 按模块正文与招标甲输入生成，已提交文件与脚本输出须一致。",
        '#import "../components.typ": *',
        "",
        f"= {esc(result['tender_a']['chapter_title'])}",
        "",
        esc("本章按合成招标甲要求组织屋面防水、节点处理与成品保护内容，保留适用历史原句并去除重复段落；缺失参数进入待核清单，不沿用历史旧值。"),
        "",
    ]
    sections = [
        ("基层检查", ["b01"]),
        ("施工工序", ["b02"]),
        ("节点处理检查", ["b03"]),
        ("交接记录与成品保护", ["b04", "b05"]),
        ("归档与记录提示", ["b06", "b07"]),
    ]
    for heading, block_ids in sections:
        lines.append(f"== {esc(heading)}")
        lines.append("")
        for block_id in block_ids:
            lines.append(esc(texts[block_id]))
            lines.append("")
    lines.append(f"== {esc('待核清单')}")
    lines.append("")
    lines.append(esc("以下参数在本次输入中缺失，不填历史旧值，取得对应依据后回填："))
    lines.append("")
    for item in bound["pending"]:
        label = f"{item['label']}（{item['key']}）：影响块 {'、'.join(item['blocks'])}，所需依据类型为{item['needed_from']}。"
        lines.append("+ " + esc(label))
    lines.append("")
    return "\n".join(lines), bound


def _render_main_typ() -> str:
    """文字型入口：等价于 examples/template-document-min 的 traditional 参数组。"""
    params = [
        ("title", "合成招标甲屋面防水技术标"),
        ("subtitle", "屋面防水施工方法（合成试点样稿）"),
        ("tenderer", "合成投标人"),
        ("date", "2026年12月"),
        ("header-text", "合成招标甲屋面防水技术标"),
    ]
    lines = [
        "// TenderBlueprint 文字型样稿入口（合成试点，可复制到仓库外，只需 Typst 与系统字体）",
        "// 编译：在本目录执行 `typst compile main.typ`。参数组与 templates/document 的 traditional 样式等价，",
        "// 章节文件保持 build --mode document 可用的相对 import 形态（见 README.md）。",
        "",
        '#import "base.typ": tb-document',
        "",
        "#show: tb-document.with(",
    ]
    for key, value in params:
        lines.append(f"  {key}: {json.dumps(value, ensure_ascii=False)},")
    lines += [
        '  page-numbering: "1",',
        '  paper: "a4",',
        "  landscape: false,",
        "  margin-x: 2.5,",
        "  margin-y: 2.5,",
        '  font-body: ("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif"),',
        '  font-heading: ("SimHei", "Noto Sans SC", "Source Han Sans", "DejaVu Sans"),',
        "  font-size: 10.5,",
        "  body-leading: 0.9383,",
        "  first-indent: 2,",
        "  show-cover: true,",
        "  show-toc: true,",
        "  heading-bold: true,",
        ")",
        "",
        '#include "chapters/01-roof-waterproof.typ"',
        "",
    ]
    return "\n".join(lines)


DOCUMENT_README = """# 文字型样稿（document/，合成试点）

由 `../build_corpus.py` 用屋面防水模块＋合成招标甲输入生成：封面与目录
参数在 `main.typ`，正文在 `chapters/01-roof-waterproof.typ`；
`base.typ`、`components.typ` 是 `templates/document/` 下同名文件的
逐字副本（与 S22c 最小工程同一做法），无其他资源依赖。

## 编译

把本目录整份复制到仓库外，在目录内执行：

```text
typst compile main.typ
```

- Typst：0.15.1（仓库已验证版本）；字体用回退列表（SimSun/SimHei 优先），
  缺失字体自动跳过，观感与分页可能略有差异。
- 本样稿为合成试点草稿，缺失参数在正文以待核标记呈现并汇总于
  「待核清单」章节，不填历史旧值；页数不得超过招标甲页限，验收见
  `../README.md` 与 `tests/test_s23_roof_pilot.py`。

## 与 build --mode document 的关系

章节文件用相对路径 `#import "../components.typ"`，与
`build --mode document` 物化后的 `typesetting/document/chapters/`
布局一致；本目录本身是独立 Typst 工程（不读 `document_config.json`），
从本示例升级到带配置的构建工程时，参数对应见
`docs/templates/minimal-examples.md`。
"""


def build_document(document_dir: Path | str, result: dict) -> dict:
    """写文字型样稿工程：模板逐字副本＋入口＋章节＋README（无二进制资源）。"""
    root = Path(document_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    for name in ("base.typ", "components.typ"):
        source = REPO_ROOT / "templates" / "document" / name
        (root / name).write_bytes(source.read_bytes())
    chapter_text, bound = render_document_chapter(result)
    chapters_dir = root / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    (chapters_dir / "01-roof-waterproof.typ").write_text(
        chapter_text, encoding="utf-8", newline="\n"
    )
    (root / "main.typ").write_text(_render_main_typ(), encoding="utf-8", newline="\n")
    (root / "README.md").write_text(DOCUMENT_README, encoding="utf-8", newline="\n")
    return {"chapter_text": chapter_text, "bound": bound}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S23a 合成语料生成与屋面模块蒸馏（全合成，不读真实资料）")
    parser.add_argument(
        "--source-dir",
        default=str(REPO_ROOT / ".research-cache" / "distill-roof" / "source"),
        help="合成 DOCX 与招标 JSON 输出目录（默认仓库内被 gitignore 的缓存目录）",
    )
    parser.add_argument(
        "--expected-dir",
        default=str(REPO_ROOT / "examples" / "distill-roof" / "expected"),
        help="sanitized 模块工作区输出目录",
    )
    parser.add_argument(
        "--document-dir",
        default=str(REPO_ROOT / "examples" / "distill-roof" / "document"),
        help="文字型样稿输出目录",
    )
    args = parser.parse_args(argv)
    corpus = build_corpus(args.source_dir)
    result = distill_corpus(corpus["source_dir"])
    write_expected(args.expected_dir, result)
    built = build_document(args.document_dir, result)
    print("合成语料已生成（源目录不入 Git）")
    for key in ("A", "B", "C", "D"):
        print(f"来源 {key}: {result['source_ids'][key]}")
    print(f"模块: {', '.join(m['module_id'] for m in result['modules'])}")
    print(f"待核参数: {', '.join(p['key'] for p in built['bound']['pending'])}")
    print("expected/ 工作区与差异表、document/ 样稿已写入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = [
    "FORBIDDEN_TERMS",
    "HISTORY_DOCS",
    "OLD_BUILDING_A",
    "OLD_BUILDING_B",
    "OLD_DURATION",
    "OLD_MATERIAL",
    "OLD_THICKNESS",
    "SENT_ARCHIVE_OLD",
    "SENT_ARCHIVE_PARAM",
    "SENT_BASE",
    "SENT_COATING_1",
    "SENT_COATING_2",
    "SENT_D11",
    "SENT_HANDOVER",
    "SENT_NODE",
    "SENT_OLD_SCHEDULE",
    "SENT_PROCESS_OLD",
    "SENT_PROCESS_PARAM",
    "SENT_PROTECT",
    "SENT_RAIN_1",
    "SENT_RAIN_2",
    "TENDER_A",
    "TENDER_B",
    "build_corpus",
    "build_document",
    "distill_corpus",
    "main",
    "render_document_chapter",
    "write_expected",
]
