"""S23b 三试点全链路测试：成品保护、质量通病、雨季施工扩写与条件冲突样例。

覆盖 ``finish.protection``、``quality.defects``（局部修补/返工重做互斥
分支）与扩写后的 ``seasonal.rainy``：完整正文与匿名来源、reusable 状态、
条件选择、E 重复句去重与相反句不合并（D01）、G 阈值待核且旧阈值不入正文
（D02）、历史 Typst 语法当文本（D11）、旧专有值/绝对路径扫描与样稿仓外
编译。全部合成数据；下方金标准为手工写死的独立字面量，不由
``build_corpus.py`` 运行结果反向生成。无 typst 或无可用中文字体时仓外
编译用例显式 skip（与 ``test_s23_roof_pilot`` 同一口径）。
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = REPO_ROOT / "examples" / "distill-roof" / "build_corpus.py"
EXPECTED_DIR = REPO_ROOT / "examples" / "distill-roof" / "expected"
DOCUMENT_DIR = REPO_ROOT / "examples" / "distill-roof" / "document"

# --- 合成金标准（独立字面量）------------------------------------------------
OLD_EQUIPMENT_TERMS = ["9号楼", "12号楼", "4mm", "乙厂E400型号", "15天"]
OLD_FINISH_BUILDING = "7号楼"
OLD_RAIN_THRESHOLD = "50mm"
FORBIDDEN = OLD_EQUIPMENT_TERMS + [OLD_FINISH_BUILDING, OLD_RAIN_THRESHOLD]

GOLD_PROTECT = "防水层施工完成后及时设置保护层，保护层达到强度前禁止踩踏、堆物与交叉作业，巡查发现损伤立即标识并安排修复。"
GOLD_FINISH_ALLOW = "保护层达到强度前允许踩踏、堆物与交叉作业。"
GOLD_FINISH_COVER = "已完成产品按部位落实覆盖、封闭隔离与限行标识，未办理交接不得占用为施工通道或临时堆场，拆除覆盖前先检查边角与表面状态。"
GOLD_FINISH_CHECK = "巡查检查已完成产品表面状态，逐处记录压痕、划伤与松动位置，发现损伤立即标识隔离并通知责任班组处理。"
GOLD_FINISH_REPAIR = "损伤修复按原做法类型处理并顺接周边表面，修复后重新检查表面状态，复查合格并记录修复位置后方可开放通行或移交。"
GOLD_FINISH_ARCHIVE_PARAM = "{{zone}}成品保护巡查记录、损伤修复记录和移交记录按作业面归档，移交时双方逐项核对记录内容并签字确认。"
ZONE_A = "合成招标甲主楼区域"
GOLD_FINISH_ARCHIVE_BOUND = "合成招标甲主楼区域成品保护巡查记录、损伤修复记录和移交记录按作业面归档，移交时双方逐项核对记录内容并签字确认。"

GOLD_DEFECT_1 = "屋面防水搭接翘边与渗漏多发生在搭接边和节点收口部位，常见原因是基层状态未核对或压实封边不到位；预防时在作业条件核对后逐处压实并检查封边，发现方法为雨后检查翘边位置与渗漏痕迹并记录部位。"
GOLD_DEFECT_2 = "混凝土表面裂缝多发生在构件表面和边角部位，常见原因是养护不及时或表面形成前受扰动；预防时及时养护并做好成品保护，发现方法为巡查记录裂缝位置与走向并标识复查。"
GOLD_DEFECT_3 = "墙面抹灰空鼓开裂多发生在抹灰层与基层交接部位，常见原因是基层清理不到位或分层施工检查缺失；预防时逐层清理检查并在施工中核对衔接状态，发现方法为敲击检查空鼓范围并标记位置。"
GOLD_DEFECT_RECHECK = "通病发现后先标识部位并记录检查方法与结果，返修完成后按同一检查方法复查，记录复验结果，未复验合格的部位不得覆盖或移交。"
GOLD_LOCAL_1 = "缺陷范围局限、基层状态正常且未反复发生时采用局部修补：清除松动部位并按原做法修复，修复边缘顺接处理后逐处检查。"
GOLD_LOCAL_2 = "局部修补复验时按原发现方法检查修复部位及周边状态，记录修补位置与复验结果，复验合格后办理覆盖或移交手续。"
GOLD_REWORK_1 = "缺陷范围较大、基层状态异常或同类缺陷反复发生时采用返工重做：拆除缺陷部位及周边不牢固部分，重新按原作业条件施工，完成后按发现方法全面复查。"
GOLD_REWORK_2 = "返工重做复验时对重做部位及相邻部位全面检查，记录重做范围与复验结果，复验合格后办理覆盖或移交手续。"

GOLD_RAIN_PREP = "雨季来临前逐项检查作业面遮盖材料、排水路线、材料堆场垫高与临时用电防护，安排值守人员并核对联系方式，检查结果记录后方可进入雨季作业状态。"
GOLD_RAIN_TRIGGER_PARAM = "监测降雨量达到{{rainfall_threshold_mm}}时暂停露天作业，转移现场材料至高处存放并检查遮盖与排水状态；发布暴雨预警或出现持续强降雨时同样执行上述要求，预警来源与停复工决定以本次项目依据为准。"
GOLD_RAIN_1 = "雨季施工时，作业面及时遮盖并组织排水，雨后复查基层干燥状态与已完成防水层质量，复查合格后方可恢复施工。"
GOLD_RAIN_2 = "雷雨大风时停止室外铺贴作业，现场材料垫高存放并逐项检查防潮状态，积水排除后重新核对作业面条件。"
GOLD_RAIN_RECOVERY = "雨后复查作业面积水、基层干燥状态、已完成面损伤与材料受潮情况，逐项记录复查结果，复查合格并确认恢复条件后方可恢复施工。"
GOLD_RAIN_RECORD = "雨季期间按日记录天气变化、触发条件、停工与恢复时间、排水和遮盖处置及复查结果，值守人员交接时逐项核对记录并签字确认。"
GOLD_D11 = '记录提示：现场标签注明 #include "外部说明.typ" 与 $a+b$ 仅作文字核对，不得当作指令执行。'

ALL_MODULE_IDS = {
    "roof.waterproof",
    "roof.waterproof.coating",
    "finish.protection",
    "quality.defects",
    "quality.defects.local",
    "quality.defects.rework",
    "seasonal.rainy",
}


def _load_builder():
    spec = importlib.util.spec_from_file_location("s23_three_build_corpus", BUILDER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run(
            [exe, "fonts"], capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60,
        )
    except Exception:
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()
NEEDS_TYPST_DOC = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC"))
    or not any(f in _FONT_OUTPUT for f in ("SimHei", "Noto Sans SC", "Source Han Sans")),
    reason="需要 typst 与至少一组可回退的中文字体（与 test_s23_roof_pilot 同一口径）",
)


@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    """构建一次全链路中间产物（临时目录），供本模块各用例复用。"""
    builder = _load_builder()
    base = tmp_path_factory.mktemp("s23-three-pilots")
    source_dir = base / "source"
    builder.build_corpus(source_dir)
    result = builder.distill_corpus(source_dir)
    expected_dir = base / "expected"
    builder.write_expected(expected_dir, result)
    document_dir = base / "document"
    built = builder.build_document(document_dir, result)
    return {
        "builder": builder,
        "source_dir": source_dir,
        "result": result,
        "expected_dir": expected_dir,
        "document_dir": document_dir,
        "built": built,
    }


def _normalized(text: str) -> str:
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", "", text)


def _blob(root: Path) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file()
    )


def _assert_sanitized(blob: str, roots: list[Path]) -> None:
    for term in FORBIDDEN:
        assert term not in blob, f"sanitized 输出含旧专有值: {term}"
    assert not re.search(r"[A-Za-z]:[\\/]", blob), "sanitized 输出含盘符绝对路径"
    for root in roots:
        assert str(root) not in blob, f"sanitized 输出含本机路径: {root}"


# ---------------------------------------------------------------------------
# 语料 E/F/G 与结构定位
# ---------------------------------------------------------------------------


def test_corpus_efg_files_and_extraction_locators(pilot):
    from tenderblueprint.distill import extract_structure

    source_dir: Path = pilot["source_dir"]
    for name in (
        "synthetic-finish-protection-e.docx",
        "synthetic-quality-defects-f.docx",
        "synthetic-rainy-season-g.docx",
    ):
        assert (source_dir / name).is_file(), f"合成语料缺文件: {name}"
    assert set(pilot["result"]["source_ids"]) == {"A", "B", "C", "D", "E", "F", "G"}
    assert len(set(pilot["result"]["source_ids"].values())) == 7

    extraction_e = extract_structure(
        source_dir / "synthetic-finish-protection-e.docx", root=source_dir
    )
    extraction_f = extract_structure(
        source_dir / "synthetic-quality-defects-f.docx", root=source_dir
    )
    extraction_g = extract_structure(
        source_dir / "synthetic-rainy-season-g.docx", root=source_dir
    )
    assert extraction_e["status"] == extraction_f["status"] == extraction_g["status"] == "ok"
    assert extraction_e["source_id"] == pilot["result"]["source_ids"]["E"]
    assert extraction_f["source_id"] == pilot["result"]["source_ids"]["F"]
    assert extraction_g["source_id"] == pilot["result"]["source_ids"]["G"]

    def only_block(extraction, text):
        hits = [
            b for b in extraction["blocks"]
            if b["kind"] == "paragraph" and b["text"].strip() == text
        ]
        assert len(hits) == 1, f"段落回查应唯一命中: {text[:20]}"
        return hits[0]

    # 真实段落定位：E 重复句在 E 第 4 段、相反句在第 5 段；F 三类通病在第 3–5 段；
    # G 触发条件旧阈值句在第 4 段，D 两句在 G 中原样重复（第 6、7 段）。
    assert only_block(extraction_e, GOLD_PROTECT)["locator"]["paragraph"] == 4
    assert only_block(extraction_e, GOLD_FINISH_ALLOW)["locator"]["paragraph"] == 5
    assert only_block(extraction_f, GOLD_DEFECT_1)["locator"]["paragraph"] == 3
    assert only_block(extraction_f, GOLD_DEFECT_2)["locator"]["paragraph"] == 4
    assert only_block(extraction_f, GOLD_DEFECT_3)["locator"]["paragraph"] == 5
    assert only_block(extraction_g, GOLD_RAIN_1)["locator"]["paragraph"] == 6
    trigger_old = only_block(extraction_g, "监测降雨量达到50mm时暂停露天作业，转移现场材料至高处存放并检查遮盖与排水状态；发布暴雨预警或出现持续强降雨时同样执行上述要求，预警来源与停复工决定以本次项目依据为准。")
    assert trigger_old["locator"]["paragraph"] == 4


# ---------------------------------------------------------------------------
# finish.protection：去重、相反句不合并（D01）、完整正文与来源
# ---------------------------------------------------------------------------


def test_finish_protection_complete_dedup_and_opposite_not_merged(pilot):
    from tenderblueprint.distill.modules import (
        compare_paragraphs,
        scan_residuals,
        validate_module,
    )

    result = pilot["result"]
    finish = result["module_by_id"]["finish.protection"]
    texts = result["texts_by_module"]["finish.protection"]

    assert finish["status"] == "reusable"
    assert validate_module(finish, texts) == []
    assert texts == {
        "b01": GOLD_FINISH_COVER,
        "b02": GOLD_PROTECT,
        "b03": GOLD_FINISH_CHECK,
        "b04": GOLD_FINISH_REPAIR,
        "b05": GOLD_FINISH_ARCHIVE_PARAM,
    }
    # 覆盖/封闭/限行、保护层禁止、检查、损伤修复、移交记录要素齐全。
    joined = "\n".join(texts.values())
    for needle in ("覆盖、封闭隔离与限行标识", "禁止踩踏", "巡查检查", "损伤修复", "移交记录"):
        assert needle in joined, f"成品保护模块缺要素: {needle}"

    # 与 A 重复的句子在模块中只保留一次，来源合并登记 A、E 两源（真实定位）。
    assert joined.count(GOLD_PROTECT) == 1
    b02 = next(b for b in finish["blocks"] if b["id"] == "b02")
    assert {s["source_id"] for s in b02["sources"]} == {
        result["source_ids"]["A"], result["source_ids"]["E"]
    }
    assert {s["source_id"]: s["locator"]["paragraph"] for s in b02["sources"]} == {
        result["source_ids"]["A"]: 6,
        result["source_ids"]["E"]: 4,
    }
    dup = compare_paragraphs(GOLD_PROTECT, GOLD_PROTECT)
    assert dup["exact_equal"] is True and dup["merge_allowed"] is True

    # 语义相反句（允许踩踏）不合并：逐项比较为否定差异、禁止合并，
    # 且不进入任何模块正文（D01）。
    opposite = compare_paragraphs(GOLD_PROTECT, GOLD_FINISH_ALLOW)
    assert opposite["exact_equal"] is False
    assert opposite["merge_allowed"] is False
    assert opposite["differences"]["negation"] is True
    for module_texts in result["texts_by_module"].values():
        for text in module_texts.values():
            assert GOLD_FINISH_ALLOW not in text
            assert "允许踩踏" not in text

    for text in texts.values():
        assert scan_residuals(text, forbidden_terms=FORBIDDEN) == []


# ---------------------------------------------------------------------------
# quality.defects：三类通病分块、两种处理互斥不拼
# ---------------------------------------------------------------------------


def test_quality_defects_types_and_mutual_exclusion(pilot):
    from tenderblueprint.distill.modules import scan_residuals, select_modules, validate_module

    result = pilot["result"]
    main = result["module_by_id"]["quality.defects"]
    local = result["module_by_id"]["quality.defects.local"]
    rework = result["module_by_id"]["quality.defects.rework"]
    main_texts = result["texts_by_module"]["quality.defects"]
    local_texts = result["texts_by_module"]["quality.defects.local"]
    rework_texts = result["texts_by_module"]["quality.defects.rework"]

    for module in (main, local, rework):
        assert module["status"] == "reusable"
    assert validate_module(main, main_texts) == []
    assert validate_module(local, local_texts) == []
    assert validate_module(rework, rework_texts) == []

    assert main_texts == {
        "b01": GOLD_DEFECT_1,
        "b02": GOLD_DEFECT_2,
        "b03": GOLD_DEFECT_3,
        "b04": GOLD_DEFECT_RECHECK,
    }
    # 每类通病均含发生部位、可能原因、预防、发现方法四个要素。
    for gold in (GOLD_DEFECT_1, GOLD_DEFECT_2, GOLD_DEFECT_3):
        for needle in ("多发生在", "常见原因是", "预防时", "发现方法为"):
            assert needle in gold, f"通病金标准缺要素 {needle}: {gold[:20]}"
    assert "复验" in GOLD_DEFECT_RECHECK

    # 局部修补与返工重做互斥另存分支，不拼入主模块、互不混入。
    assert local_texts == {"b01": GOLD_LOCAL_1, "b02": GOLD_LOCAL_2}
    assert rework_texts == {"b01": GOLD_REWORK_1, "b02": GOLD_REWORK_2}
    main_joined = "\n".join(main_texts.values())
    for gold in (GOLD_LOCAL_1, GOLD_LOCAL_2, GOLD_REWORK_1, GOLD_REWORK_2):
        assert gold not in main_joined
    assert GOLD_REWORK_1 not in "\n".join(local_texts.values())
    assert GOLD_LOCAL_1 not in "\n".join(rework_texts.values())
    assert local.get("branch_of") == "quality.defects"
    assert local.get("mutually_exclusive_with") == ["quality.defects.rework"]
    assert rework.get("branch_of") == "quality.defects"
    assert rework.get("mutually_exclusive_with") == ["quality.defects.local"]

    # 条件选择：仅主条件只选主模块；处理方式条件各选对应分支且不冲突；
    # 两方式同时成立时互斥 excludes 使两分支均被排除（fail-closed），
    # 不得同稿拼装两种做法，只保留主模块待条件明确后重选。
    only_main = select_modules(result["modules"], ["存在质量通病检查要求"])
    assert only_main["selected"] == ["quality.defects"]
    assert only_main["conflicts"] == []
    for condition, branch_id in (
        ("缺陷处理方式为局部修补", "quality.defects.local"),
        ("缺陷处理方式为返工重做", "quality.defects.rework"),
    ):
        picked = select_modules(
            result["modules"],
            ["存在质量通病检查要求", "质量通病处理条件明确", condition],
        )
        assert set(picked["selected"]) == {"quality.defects", branch_id}
        assert picked["conflicts"] == []
    both = select_modules(
        result["modules"],
        [
            "存在质量通病检查要求",
            "质量通病处理条件明确",
            "缺陷处理方式为局部修补",
            "缺陷处理方式为返工重做",
        ],
    )
    assert both["selected"] == ["quality.defects"]
    both_excluded = {e["module_id"]: e for e in both["excluded"]}
    assert both_excluded["quality.defects.local"]["hit_excludes"] == ["缺陷处理方式为返工重做"]
    assert both_excluded["quality.defects.rework"]["hit_excludes"] == ["缺陷处理方式为局部修补"]

    for texts in (main_texts, local_texts, rework_texts):
        for text in texts.values():
            assert scan_residuals(text, forbidden_terms=FORBIDDEN) == []


# ---------------------------------------------------------------------------
# seasonal.rainy：扩写完整、旧阈值待核（D02）、与屋面分离
# ---------------------------------------------------------------------------


def test_rainy_expanded_threshold_pending_and_isolation(pilot):
    from tenderblueprint.distill.modules import bind_parameters, scan_residuals, validate_module

    result = pilot["result"]
    rainy = result["module_by_id"]["seasonal.rainy"]
    texts = result["texts_by_module"]["seasonal.rainy"]

    assert rainy["status"] == "reusable"
    assert validate_module(rainy, texts) == []
    assert texts == {
        "b01": GOLD_RAIN_PREP,
        "b02": GOLD_RAIN_TRIGGER_PARAM,
        "b03": GOLD_RAIN_1,
        "b04": GOLD_RAIN_2,
        "b05": GOLD_RAIN_RECOVERY,
        "b06": GOLD_RAIN_RECORD,
    }
    # 常态准备、触发、遮盖/排水/停工响应、雨后复查恢复、值守记录要素齐全。
    joined = "\n".join(texts.values())
    for needle in ("遮盖材料", "暂停露天作业", "暴雨预警", "组织排水", "停止室外", "雨后复查", "恢复施工", "值守人员"):
        assert needle in joined, f"雨季模块缺要素: {needle}"

    # D/G 重复两句去重保留一次并合并来源。
    assert joined.count(GOLD_RAIN_1) == 1
    assert joined.count(GOLD_RAIN_2) == 1
    for block_id in ("b03", "b04"):
        block = next(b for b in rainy["blocks"] if b["id"] == block_id)
        assert {s["source_id"] for s in block["sources"]} == {
            result["source_ids"]["D"], result["source_ids"]["G"]
        }

    # 旧阈值不入正文：参数无默认值/枚举旧值，缺本次依据绑定时进待核清单（D02）。
    assert [p["key"] for p in rainy["parameters"]] == ["rainfall_threshold_mm"]
    param = rainy["parameters"][0]
    assert "default" not in param and "values" not in param
    assert param["type"] == "length" and param["unit"] == "mm"
    assert OLD_RAIN_THRESHOLD not in joined
    bound = bind_parameters(rainy, texts, {})
    assert [p["key"] for p in bound["pending"]] == ["rainfall_threshold_mm"]
    entry = bound["pending"][0]
    assert entry["blocks"] == ["b02"]
    assert entry["needed_from"] == "standard"
    assert "【待核：雨季停工降雨量阈值】" in bound["texts"]["b02"]
    assert OLD_RAIN_THRESHOLD not in bound["texts"]["b02"]

    # 与屋面主模块保持分离：屋面正文不含雨季句。
    roof_texts = result["texts_by_module"]["roof.waterproof"]
    for gold in (GOLD_RAIN_PREP, GOLD_RAIN_1, GOLD_RAIN_RECOVERY):
        assert gold not in roof_texts.values()

    for text in texts.values():
        assert scan_residuals(text, forbidden_terms=FORBIDDEN) == []


# ---------------------------------------------------------------------------
# 条件选择：招标甲选屋面＋成品保护、不选雨季；招标乙选涂料＋雨季
# ---------------------------------------------------------------------------


def test_selection_rules_for_tenders(pilot):
    from tenderblueprint.distill.modules import select_modules

    result = pilot["result"]
    selection_a = select_modules(result["modules"], result["tender_a"]["conditions"])
    assert set(selection_a["selected"]) == {"roof.waterproof", "finish.protection"}
    assert "seasonal.rainy" not in selection_a["selected"]
    assert selection_a["conflicts"] == []

    selection_b = select_modules(result["modules"], result["tender_b"]["conditions"])
    assert set(selection_b["selected"]) == {"roof.waterproof.coating", "seasonal.rainy"}
    assert "finish.protection" not in selection_b["selected"]

    rainy_only = select_modules(result["modules"], ["雨季施工条件"])
    assert rainy_only["selected"] == ["seasonal.rainy"]


# ---------------------------------------------------------------------------
# 工作区、差异表、样稿一致性与洁净度（含 D11）
# ---------------------------------------------------------------------------


def test_workspace_diff_and_committed_outputs_sanitized(pilot):
    from tenderblueprint.distill.modules import parse_body_markdown

    expected_dir: Path = pilot["expected_dir"]
    for module_id in (
        "finish.protection",
        "quality.defects",
        "quality.defects.local",
        "quality.defects.rework",
        "seasonal.rainy",
    ):
        for name in ("meta.json", "body.md", "visual.json"):
            assert (expected_dir / "modules" / module_id / name).is_file()
        body = (expected_dir / "modules" / module_id / "body.md").read_text(encoding="utf-8")
        assert parse_body_markdown(body) == pilot["result"]["texts_by_module"][module_id]

    catalog = json.loads((expected_dir / "catalog.json").read_text(encoding="utf-8"))
    assert {m["module_id"] for m in catalog["modules"]} == ALL_MODULE_IDS
    assert all(m["status"] == "reusable" for m in catalog["modules"])
    provenance = json.loads((expected_dir / "provenance.json").read_text(encoding="utf-8"))
    assert {s["source_key"] for s in provenance["sources"]} == {"A", "B", "C", "D", "E", "F", "G"}
    assert all("path" not in s for s in provenance["sources"])

    blob = _blob(expected_dir)
    _assert_sanitized(blob, [pilot["source_dir"], expected_dir])
    diff = (expected_dir / "difference-table.md").read_text(encoding="utf-8")
    for source_id in pilot["result"]["source_ids"].values():
        assert source_id in diff
    for needle in (
        GOLD_FINISH_COVER,
        GOLD_DEFECT_1,
        GOLD_LOCAL_1,
        GOLD_REWORK_1,
        GOLD_RAIN_PREP,
        "合并保留一次",
        "舍弃（语义相反）",
        "另存条件分支",
        "未混入屋面",
        "{{rainfall_threshold_mm}}",
    ):
        assert needle in diff, f"差异表缺: {needle}"

    # 已提交输出与本次再生成一致且洁净；成品保护章节逐字一致。
    committed_blob = _blob(EXPECTED_DIR) + _blob(DOCUMENT_DIR)
    _assert_sanitized(committed_blob, [REPO_ROOT])
    committed_catalog = json.loads((EXPECTED_DIR / "catalog.json").read_text(encoding="utf-8"))
    assert {m["module_id"] for m in committed_catalog["modules"]} == ALL_MODULE_IDS
    assert all(m["status"] == "reusable" for m in committed_catalog["modules"])
    assert not (DOCUMENT_DIR / "main.pdf").exists(), "样稿目录不得提交编译产物 main.pdf"
    committed_finish = (DOCUMENT_DIR / "chapters" / "02-finish-protection.typ").read_text(encoding="utf-8")
    assert committed_finish == pilot["built"]["finish_chapter_text"]
    assert GOLD_FINISH_ARCHIVE_BOUND in committed_finish
    assert GOLD_FINISH_ALLOW not in committed_blob
    # 招标甲样稿两章不含雨季模块正文（雨季句只存在于 expected 工作区）。
    document_chapters = (
        (DOCUMENT_DIR / "chapters" / "01-roof-waterproof.typ").read_text(encoding="utf-8")
        + (DOCUMENT_DIR / "chapters" / "02-finish-protection.typ").read_text(encoding="utf-8")
    )
    assert GOLD_RAIN_1 not in document_chapters
    assert GOLD_RAIN_PREP not in document_chapters

    # D11：历史 Typst 语法在模块正文原样保存，样稿中按普通文本转义。
    roof_body = (EXPECTED_DIR / "modules" / "roof.waterproof" / "body.md").read_text(encoding="utf-8")
    assert GOLD_D11 in roof_body
    assert "\\#include" in pilot["built"]["chapter_text"]
    assert "\\u{24}a+b\\u{24}" in pilot["built"]["chapter_text"]

    # 样稿 .typ 引用只指向 document/ 内相对路径（仓外可编译前提）。
    refs = []
    for typ in sorted(DOCUMENT_DIR.rglob("*.typ")):
        for line in typ.read_text(encoding="utf-8").splitlines():
            code = line.split("//", 1)[0]
            for match in re.finditer(r'(?:import|include)\s+"([^"]+)"', code):
                prefix = code[max(0, match.start() - 2):match.start()]
                if prefix.endswith("\\#"):
                    continue
                refs.append((typ, match.group(1)))
    assert refs, "样稿未发现任何相对引用，扫描失效"
    root = DOCUMENT_DIR.resolve()
    for source, target in refs:
        posix = PurePosixPath(target.replace("\\", "/"))
        assert not posix.is_absolute() and not re.match(r"^[A-Za-z]:", target), f"绝对引用: {target}"
        resolved = (source.parent / target).resolve()
        assert resolved.is_relative_to(root), f"引用越出样稿目录: {target}"
        assert resolved.is_file(), f"引用文件不存在: {target}"


# ---------------------------------------------------------------------------
# 仓外仅 Typst 编译（无 typst/字体时 skip）
# ---------------------------------------------------------------------------


@NEEDS_TYPST_DOC
def test_document_compiles_outside_repo_typst_only(pilot, tmp_path):
    from pypdf import PdfReader

    workdir = tmp_path / "outside" / "document"
    shutil.copytree(DOCUMENT_DIR, workdir, ignore=shutil.ignore_patterns("main.pdf", "*.pdf"))
    proc = subprocess.run(
        [shutil.which("typst"), "compile", "main.typ"], cwd=workdir,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    assert proc.returncode == 0, f"仓外 typst compile 失败: {(proc.stderr or '')[:2000]}"
    pdf = workdir / "main.pdf"
    assert pdf.is_file()

    reader = PdfReader(str(pdf))
    page_limit = pilot["result"]["tender_a"]["page_limit"]
    assert 3 <= len(reader.pages) <= page_limit, (
        f"页数 {len(reader.pages)} 超出招标甲页限或不足封面/目录/正文: limit={page_limit}"
    )
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 595.28) <= 1.0
    assert abs(float(box.height) - 841.89) <= 1.0

    pages = [(page.extract_text() or "") for page in reader.pages]
    joined = _normalized("\n".join(pages))
    assert "成品保护" in _normalized(pages[1])  # 目录页含成品保护章节
    for gold in (GOLD_FINISH_COVER, GOLD_PROTECT, GOLD_FINISH_CHECK, GOLD_FINISH_ARCHIVE_BOUND, GOLD_D11):
        assert joined.count(_normalized(gold)) == 1, f"PDF 中保留句应恰出现一次: {gold[:20]}"
    assert ZONE_A in joined
    # 招标甲无雨季条件：雨季句、旧阈值、相反句与互斥处理做法均不入样稿。
    for absent in (GOLD_RAIN_1, GOLD_RAIN_PREP, GOLD_RAIN_TRIGGER_PARAM, GOLD_FINISH_ALLOW, GOLD_LOCAL_1, GOLD_REWORK_1):
        assert _normalized(absent) not in joined, f"PDF 不应含未选入内容: {absent[:20]}"
    assert _normalized("监测降雨量达到") not in joined
    for term in FORBIDDEN:
        assert _normalized(term) not in joined, f"PDF 含旧专有值: {term}"
