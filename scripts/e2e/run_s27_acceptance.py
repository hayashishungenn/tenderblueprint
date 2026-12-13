# -*- coding: utf-8 -*-
"""S27 综合验收运行器（断源盲验 A–E）：只处理全合成盲验项目，不注册 CLI。

盲验项目（开发期未使用过）：标题/章序/材料/部位均为新值——地下室底板防渗
（水泥基渗透结晶主工法 + 聚氨酯涂膜互斥分支）、后浇带处理、交接归档。
与 S23 屋面试点、S26 组稿示例无共用标题、章名、材料值与保留句。

案例：
- A 盲验：模块工作区 → 私有包（``private``）→ 隐藏工作区 → 仅用包双模式组稿
  → 复制到仓库外 ``typst compile`` → 选材/原句/去重/旧值清零/待核内联在
  正文/缺项与缺图/页码回填/私有路径零泄漏，并含 D01 否定句、D06 调换页码。
- B 断源：包复制到干净目录，原工作区/来源根/原库改名隐藏，``rebuild_catalog``
  + 组稿 + 仓外编译；用 ``sys.addaudithook`` 记录对隐藏路径的 ``open`` 访问数。
- C 修订冲突：补遗换材料（水泥基 → 聚氨酯）、删除后浇带要求；同时人工修改
  一个无关段落（交接块，保留）与一个受影响段落（水泥基块，冲突）。compose
  本体无三方合并入口，本运行器按任务书 5.3 规则在验收层生成内部差异表：
  仅手改段原样保留（回写新稿）、双方均变化段移入差异表退出交付正文。
- D 撤销/回退：撤销水泥基模块后引用项目/目录/新组稿标失效；回退到旧版
  不能重新启用被撤销模块（库级撤销清单跨版本生效）。
- E 私有隔离：公开合成包植入私有来源 ID/绝对路径/私有批注/二进制资产/
  非合成 provenance 必须拒绝；期望私有包指向公开包 fail-closed；Git 跟踪
  差异、公开示例、生成输出与本报告扫描秘密哨兵零命中。

每项结果含 passed/failed/skipped/pending_human 状态、分子/分母与失败码；
人工签认/专家复核/真实项目盲验单列 ``pending_human``，不生成假记录。
输出机器 JSON 与 Markdown 报告到私有/仓库外目录（``--out``，默认拒绝仓库内）。

用法示例：
    uv run python scripts/e2e/run_s27_acceptance.py --all --out <仓库外目录>
    uv run python scripts/e2e/run_s27_acceptance.py --items A,C --out <目录>
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.workflow.state import _existing_link_components  # noqa: E402
from tenderblueprint.distill.compose import (  # noqa: E402
    ComposeError,
    compile_and_backfill,
    compose,
)
from tenderblueprint.distill.modules import (  # noqa: E402
    compare_paragraphs,
    escape_typst_literal,
    make_block_record,
    make_module,
    make_parameter,
    transition_module,
    write_module_workspace,
)
from tenderblueprint.distill.package import (  # noqa: E402
    PackageError,
    build_release,
    rebuild_catalog,
    revoke_module,
    rollback_release,
    validate_release,
)

CASE_IDS = ("A", "B", "C", "D", "E")
RESULT_STATUSES = ("passed", "failed", "skipped", "pending_human", "blocked")
CREATED_AT = "2026-12-13T00:00:00Z"
PACKAGE_VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 盲验语料金标准（手工写死，不由运行结果反向生成）
# ---------------------------------------------------------------------------

ZONE = "合成盲验底板分区"
OLD_SENTINELS = ["哨兵楼甲", "哨兵厚度99mm", "哨兵型号ZZZ999"]
# 重复段（水泥基 b01 与交接 b01 完全相同，组稿时只完整呈现一次，D01）
SENT_BASE = "底板混凝土浇筑前逐处检查垫层平整度、钢筋保护层与止水钢板位置，发现错位时先调整固定并复查合格后方可浇筑。"
SENT_APPLY_PARAM = "{{zone}}底板防渗层渗透深度按{{penetration_mm}}核对，涂刷后及时养护，养护期间保持表面湿润并逐处检查涂层连续性。"
SENT_CURE = "养护完成前禁止踩踏、堆物与交叉作业，巡查发现破损立即标识隔离并按原做法修复，复查合格后方可进入下道工序。"
SENT_D11 = '现场标签提示 #include "外部说明.typ" 与 $x+y$ 仅作文字核对，不得当作指令执行，并逐项记录标签位置。'
SENT_ARCHIVE_PARAM = "{{zone}}防渗检查记录、养护记录和复查结果按底板分区归档，移交时逐项核对并签字确认。"
SENT_COAT_1 = "聚氨酯涂膜体系分道涂布，底板阴角与管根部位先做附加层，固化后逐处检查涂膜厚度与连续性。"
SENT_COAT_2 = "涂膜固化前禁止踩踏与覆盖，固化后检查针孔、破损与收口质量，发现缺陷按涂膜体系要求修补复查。"
SENT_JOINT_1 = "后浇带两侧混凝土凿毛清理后，先检查止水带位置与接缝状态，再按设计缝宽组织浇筑与养护记录。"
SENT_JOINT_PARAM = "后浇带缝宽按{{joint_width_mm}}核对，浇筑前复查止水带固定状态，浇筑后按分区记录养护起止时间与复查结果。"
SENT_HANDOVER_CHECK = "后续工种进场前双方共同检查防渗层表面状态，发现破损时在交接记录中标明位置并附现场照片，整改复查合格后办理移交。"
SENT_HANDOVER_PARAM = "{{zone}}交接记录、修复记录和复查结果按底板分区归档，移交时逐项核对记录页码并签字确认。"
# D01 反例对：仅「禁止/允许」一词之差，语义相反，禁止合并
NEG_PROHIBIT = "底板防渗层养护完成前禁止踩踏，养护完成后逐处检查表面状态并记录检查结果。"
NEG_ALLOW = "底板防渗层养护完成前允许踩踏，养护完成后逐处检查表面状态并记录检查结果。"
# D11 异同：旧型号句只存在于被隐藏的来源根哨兵文件，禁止进入任何模块/产物
MANUAL_KEEP_SENTINEL = "人工修订哨兵句：交接时同步核对底板分区平面图与现场标识。"
MANUAL_CONFLICT_SENTINEL = "人工冲突哨兵句：渗透深度按现场记录复核后再定。"
SECRET_SOURCE_ID = "s27-private-source-0001"
SECRET_NOTE_TOKEN = "PRIVATE_NOTE_S27_SENTINEL"
SECRET_PATH_TOKEN = "s27-private-secret"
SECRET_TOKENS = [SECRET_SOURCE_ID, SECRET_NOTE_TOKEN, SECRET_PATH_TOKEN]
ABS_SECRET = "C:" + chr(92) + SECRET_PATH_TOKEN + chr(92) + "file.txt"
_ABS_RE = re.compile(r"[A-Za-z]:[\\/]|\\\\[^\s\"']+|file://", re.IGNORECASE)

COND_CEMENT = "材料体系为水泥基渗透结晶"
COND_COATING = "材料体系为聚氨酯涂膜"


def _source_id(key: str) -> str:
    return "dst-" + hashlib.sha256(("s27-blind-" + key).encode("utf-8")).hexdigest()[:16]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _norm(text: str) -> str:
    text = str(text).replace("​", "").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", "", text)


def _scrub(text: str, *roots: Path | str) -> str:
    """报告脱敏：把仓库/工作根绝对路径替换为通用标签，禁止私有路径入报告。"""
    out = str(text)
    for root in roots:
        if root:
            out = out.replace(str(root), "<root>")
            out = out.replace(str(Path(root)), "<root>")
    out = out.replace(str(_REPO_ROOT), "<repo>")
    return out


def _check(name: str, ok: bool, numerator: int = 1, denominator: int = 1,
           code: str = "", detail: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "numerator": int(numerator),
            "denominator": int(denominator), "code": code, "detail": detail}


def _skipped_check(name: str, code: str, detail: str) -> dict:
    return {"name": name, "ok": False, "skipped": True, "numerator": 0,
            "denominator": 0, "code": code, "detail": detail}


def _result(case_id: str, name: str, checks: list[dict], *, codes=None,
            details=None, evidence: str = "") -> dict:
    active = [c for c in checks if not c.get("skipped")]
    skipped = [c for c in checks if c.get("skipped")]
    if any(not c["ok"] for c in active):
        status = "failed"
    elif skipped or not active:
        status = "skipped"
    else:
        status = "passed"
    return {
        "id": case_id,
        "name": name,
        "status": status,
        "numerator": sum(c["numerator"] for c in active),
        "denominator": sum(c["denominator"] for c in active),
        "checks": checks,
        "codes": codes or sorted({c["code"] for c in checks if c.get("code") and not c["ok"]}),
        "evidence": evidence,
        "details": details or {},
    }


def _failed_result(case_id: str, name: str, code: str, detail: str, *roots) -> dict:
    return _result(case_id, name, [_check("case_completed", False, 0, 1, code, _scrub(detail, *roots))],
                   codes=[code])


# ---------------------------------------------------------------------------
# 盲验工作区构建（四模块，全部 reusable）
# ---------------------------------------------------------------------------


def _to_reusable(module: dict, texts: dict[str, str]) -> dict:
    pending = transition_module(module, "pending", reason="S27 盲验合成模块：进入待核复核")
    return transition_module(
        pending, "reusable", block_texts=texts,
        reason="S27 盲验合成模块：结构与来源映射复核通过，仅作草稿素材")


def build_blind_modules() -> tuple[list[dict], dict[str, dict[str, str]]]:
    """构造四模块盲验语料（水泥基主工法/聚氨酯互斥分支/后浇带/交接）。"""
    s_a, s_b, s_c, s_d = (_source_id(k) for k in ("cement-a", "cement-b", "coat-c", "joint-d"))
    s_e = _source_id("handover-e")
    cement = make_module(
        "basement.seepage.cement",
        topics=["地下室底板", "防渗处理"],
        requires=["涉及地下室底板", COND_CEMENT],
        excludes=["仅供货", COND_COATING],
        parameters=[
            make_parameter("zone", type="text", source="drawing", label="作业区域"),
            make_parameter("penetration_mm", type="length", source="drawing",
                           label="渗透深度", unit="mm"),
        ],
        blocks=[
            make_block_record("b01", "retained", [s_a, s_b],
                              reason="两源基层检查段完全相同，去重保留一次并合并来源"),
            make_block_record("b02", "parameterized", [s_a],
                              reason="作业区域与渗透深度改为本次项目参数，缺值进待核清单"),
            make_block_record("b03", "retained", [s_a], reason="养护与成品保护原句保留"),
            make_block_record("b04", "retained", [s_b],
                              reason="历史标签提示原样保留，组稿时按普通文本转义"),
            make_block_record("b05", "parameterized", [s_b],
                              reason="归档要求并入主模块，作业区域改为参数"),
        ],
        visual={"layout": "continuous", "blocks": ["b01", "b02", "b03", "b04", "b05"]},
        review={"status": "draft_checked"},
    )
    cement_texts = {"b01": SENT_BASE, "b02": SENT_APPLY_PARAM, "b03": SENT_CURE,
                    "b04": SENT_D11, "b05": SENT_ARCHIVE_PARAM}
    coating = make_module(
        "basement.seepage.coating",
        topics=["地下室底板", "防渗处理", "聚氨酯涂膜"],
        requires=[COND_COATING],
        excludes=[COND_CEMENT, "仅供货"],
        blocks=[
            make_block_record("b01", "retained", [s_c], reason="另一材料体系另存互斥分支"),
            make_block_record("b02", "retained", [s_c], reason="涂膜固化与检查要求随分支保存"),
        ],
        visual={"layout": "continuous", "blocks": ["b01", "b02"]},
        review={"status": "draft_checked"},
        branch_of="basement.seepage.cement",
        mutually_exclusive_with=["basement.seepage.cement"],
    )
    joint = make_module(
        "basement.joint.treatment",
        topics=["后浇带", "变形缝处理"],
        requires=["涉及后浇带"],
        excludes=["仅供货"],
        parameters=[make_parameter("joint_width_mm", type="length", source="drawing",
                                   label="后浇带缝宽", unit="mm")],
        blocks=[
            make_block_record("b01", "retained", [s_d], reason="后浇带清理与检查原句保留"),
            make_block_record("b02", "parameterized", [s_d],
                              reason="缝宽改为本次项目参数，缺值进待核清单"),
        ],
        visual={"layout": "continuous", "blocks": ["b01", "b02"]},
        review={"status": "draft_checked"},
    )
    handover = make_module(
        "basement.handover",
        topics=["交接归档", "防渗处理"],
        requires=["涉及地下室底板", "存在后续交叉作业"],
        excludes=["仅供货"],
        parameters=[make_parameter("zone", type="text", source="drawing", label="作业区域")],
        blocks=[
            make_block_record("b01", "retained", [s_e],
                              reason="与水泥基主模块 b01 完全重复，组稿时只呈现一次"),
            make_block_record("b02", "parameterized", [s_e], reason="交接归档区域改为参数"),
            make_block_record("b03", "retained", [s_e], reason="交接检查原句保留"),
        ],
        visual={"layout": "continuous", "blocks": ["b01", "b02", "b03"]},
        review={"status": "draft_checked"},
    )
    modules = [
        _to_reusable(cement, cement_texts),
        _to_reusable(coating, {"b01": SENT_COAT_1, "b02": SENT_COAT_2}),
        _to_reusable(joint, {"b01": SENT_JOINT_1, "b02": SENT_JOINT_PARAM}),
        _to_reusable(handover, {"b01": SENT_BASE, "b02": SENT_HANDOVER_PARAM,
                                "b03": SENT_HANDOVER_CHECK}),
    ]
    texts = {
        "basement.seepage.cement": cement_texts,
        "basement.seepage.coating": {"b01": SENT_COAT_1, "b02": SENT_COAT_2},
        "basement.joint.treatment": {"b01": SENT_JOINT_1, "b02": SENT_JOINT_PARAM},
        "basement.handover": {"b01": SENT_BASE, "b02": SENT_HANDOVER_PARAM,
                              "b03": SENT_HANDOVER_CHECK},
    }
    return modules, texts


def build_blind_workspace(dest: Path) -> Path:
    """把盲验四模块写为模块工作区（合成来源，不含旧专有值与绝对路径）。"""
    dest = Path(dest)
    modules, texts = build_blind_modules()
    provenance = {
        "synthetic": True,
        "note": "S27 盲验合成来源；只带匿名来源 ID、哈希与段落定位，不含源文件路径",
        "sources": [
            {"source_key": key, "source_id": _source_id(key),
             "sha256": _sha("s27-blind-source-" + key), "format": "synthetic-text",
             "paragraphs": 6}
            for key in ("cement-a", "cement-b", "coat-c", "joint-d", "handover-e")
        ],
        "decisions": [
            {"block_id": "b01", "module_id": "basement.seepage.cement", "decision": "retained",
             "reason": "双源重复段去重保留一次", "source_ids": [_source_id("cement-a"), _source_id("cement-b")]},
            {"block_id": "b02", "module_id": "basement.seepage.cement", "decision": "parameterized",
             "reason": "区域与渗透深度参数化，缺值待核", "source_ids": [_source_id("cement-a")]},
            {"block_id": "b01", "module_id": "basement.seepage.coating", "decision": "retained_branch",
             "reason": "另一材料体系互斥分支", "source_ids": [_source_id("coat-c")]},
            {"block_id": "b02", "module_id": "basement.joint.treatment", "decision": "parameterized",
             "reason": "缝宽参数化，缺值待核", "source_ids": [_source_id("joint-d")]},
            {"block_id": "b03", "module_id": "basement.handover", "decision": "retained",
             "reason": "交接检查原句保留，人工修订对象", "source_ids": [_source_id("handover-e")]},
        ],
    }
    write_module_workspace(modules, texts, dest, provenance=provenance,
                           forbidden_terms=OLD_SENTINELS)
    return dest


def blind_request(mode: str = "both", *, material: str = "cement",
                  include_joint: bool = True, include_missing: bool = True) -> dict:
    """盲验 composition request：新标题/新章序（丙篇在前、甲篇在后）。"""
    if material == "cement":
        cond = COND_CEMENT
        seep_module = "basement.seepage.cement"
    else:
        cond = COND_COATING
        seep_module = "basement.seepage.coating"
    conditions = ["涉及地下室底板", cond, "存在后续交叉作业"]
    if include_joint:
        conditions.append("涉及后浇带")
    paper_chapters = []
    first_req = ["REQ-HANDOVER"] + (["REQ-JOINT"] if include_joint else [])
    paper_chapters.append({"title": "丙篇·接缝与交接安排", "req_ids": first_req})
    paper_chapters.append({"title": "甲篇·底板防渗做法", "req_ids": ["REQ-SEEP"]})
    requirements = [
        {"req_id": "REQ-SEEP", "text": "地下室底板防渗处理：涂刷养护、逐处检查涂层连续性与交接归档",
         "source_page": 7, "mandatory": True, "category": "MAND", "criterion_id": "CR-SEEP",
         "topics": ["地下室底板"], "module_ids": [seep_module],
         "required_figures": ["底板防渗节点大样图"], "response_depth": "full"},
        {"req_id": "REQ-HANDOVER", "text": "交接归档：后续工种进场前共同检查、损伤记录与复查移交",
         "source_page": 9, "mandatory": True, "category": "MAND",
         "topics": ["交接归档"], "module_ids": ["basement.handover"], "response_depth": "full"},
    ]
    if include_joint:
        requirements.append(
            {"req_id": "REQ-JOINT", "text": "后浇带与变形缝处理：凿毛清理、止水带复查与缝宽核对",
             "source_page": 11, "mandatory": True, "category": "MAND",
             "topics": ["后浇带"], "module_ids": ["basement.joint.treatment"],
             "response_depth": "full"})
    if include_missing:
        requirements.append(
            {"req_id": "REQ-MISSING", "text": "幕墙安装：构件进场验收与吊装就位检查（盲验包无对应模块）",
             "source_page": 15, "mandatory": False,
             "topics": ["幕墙安装"], "response_depth": "full"})
    return {
        "request_id": "s27-blind-001",
        "synthetic": True,
        "tender": {
            "title": "合成盲验项目技术标（地下室底板防渗）",
            "subtitle": "断源盲验合成项目（全新标题章序，合成）",
            "bid_mode": "bright",
            "date": "2026年12月（合成）",
            "page_limit": 40,
        },
        "chapters": paper_chapters,
        "conditions": conditions,
        # 只给作业区域；渗透深度与后浇带缝宽故意缺失，验证待核内联、不填旧值。
        "parameters": {"zone": ZONE},
        "requirements": requirements,
        "mode": mode,
    }


# ---------------------------------------------------------------------------
# 通用工具：目录哈希、文本扫描、仓外编译
# ---------------------------------------------------------------------------


def _fresh_dir(path: Path) -> Path:
    """独占新工作目录，保留用户文件和历次验收证据。"""
    path = path.expanduser().absolute()
    if _existing_link_components(path):
        raise ValueError("验收工作目录含链接，拒绝写入")
    try:
        path.mkdir(parents=True, exist_ok=False)
        return path
    except FileExistsError:
        if not path.is_dir() or _existing_link_components(path):
            raise
        return Path(tempfile.mkdtemp(prefix="run-", dir=path))


def _tree_hashes(root: Path) -> dict[str, str]:
    root = Path(root)
    out: dict[str, str] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _scan_texts(texts: list[str], *tokens: str) -> int:
    """统计秘密哨兵与绝对路径命中次数（只回计数，不回命中原文）。"""
    hits = 0
    for text in texts:
        for tok in tokens:
            if tok:
                hits += text.count(tok)
        hits += len(_ABS_RE.findall(text))
    return hits


def _read_texts_under(root: Path, suffixes: tuple[str, ...]) -> list[str]:
    root = Path(root)
    if not root.is_dir():
        return []
    texts = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in suffixes:
            texts.append(p.read_text(encoding="utf-8", errors="ignore"))
    return texts


def _typ_blob(root: Path) -> str:
    return "\n".join(_read_texts_under(root, (".typ",)))


def _pdf_info(pdf: Path) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    box = reader.pages[0].mediabox
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    return {"pages": len(reader.pages), "width_pt": round(float(box.width), 2),
            "height_pt": round(float(box.height), 2), "text": text}


def _compile_external(src_dir: Path, dest_dir: Path, *scrub_roots) -> dict:
    """复制源工程到仓库外目录后只用 ``typst compile main.typ`` 编译。"""
    typst = shutil.which("typst")
    if typst is None:
        return {"ok": False, "code": "typst_missing", "detail": "未找到 typst"}
    shutil.copytree(src_dir, dest_dir)
    try:
        proc = subprocess.run([typst, "compile", "main.typ"], cwd=str(dest_dir),
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "code": "compile_failed", "detail": _scrub(str(exc), *scrub_roots)[:300]}
    if proc.returncode != 0:
        return {"ok": False, "code": "compile_failed",
                "detail": _scrub((proc.stderr or proc.stdout or ""), *scrub_roots)[:500]}
    pdf = Path(dest_dir) / "main.pdf"
    if not pdf.is_file():
        return {"ok": False, "code": "compile_failed", "detail": "编译未产生 main.pdf"}
    info = _pdf_info(pdf)
    info["ok"] = True
    return info


_AUDIT = {"active": False, "prefixes": [], "hits": [], "installed": False}


def _audit_open(event: str, args) -> None:
    if event != "open" or not _AUDIT["active"] or not args:
        return
    raw = args[0]
    if isinstance(raw, int):
        return
    try:
        text = os.fspath(raw)
    except TypeError:
        return
    lowered = str(text).lower()
    if any(lowered.startswith(p) for p in _AUDIT["prefixes"]):
        _AUDIT["hits"].append(str(text))


def _install_audit() -> None:
    if not _AUDIT["installed"]:
        sys.addaudithook(_audit_open)
        _AUDIT["installed"] = True


def _build_package(workspace: Path, library: Path, version: str = PACKAGE_VERSION,
                   kind: str = "private") -> dict:
    return build_release(workspace, library, version, package_kind=kind, created_at=CREATED_AT)


def _compose_from_package(request: dict, library: Path, out_dir: Path) -> dict:
    req = copy.deepcopy(request)
    req["source"] = {"package": str(library)}
    return compose(req, out_dir)


# ---------------------------------------------------------------------------
# 案例 A：盲验
# ---------------------------------------------------------------------------


def case_a(work: Path) -> dict:
    work = _fresh_dir(Path(work))
    ws = build_blind_workspace(work / "ws-a")
    (ws / "来源根哨兵.txt").write_text(
        "旧专有值仅存于此哨兵文件：" + "、".join(OLD_SENTINELS), encoding="utf-8")
    library = work / "lib"
    _build_package(ws, library)
    release = library / "releases" / PACKAGE_VERSION
    validation = validate_release(release)
    pkg_hashes_before = _tree_hashes(library)
    # 隐藏原工作区：改名后仅用内容包组稿。
    hidden_ws = work / "hidden-ws-a"
    ws.rename(hidden_ws)
    ws_gone = not ws.exists()

    out = work / "out-a"
    report = _compose_from_package(blind_request("both"), library, out)
    coverage = json.loads((out / "internal" / "coverage.json").read_text(encoding="utf-8"))
    pending = json.loads((out / "internal" / "pending.json").read_text(encoding="utf-8"))["parameters"]
    gaps = json.loads((out / "internal" / "gaps.json").read_text(encoding="utf-8"))["gaps"]
    doc_blob = _typ_blob(out / "source" / "document" / "chapters")
    vis_blob = _typ_blob(out / "source" / "visual" / "pages")
    by_req = {r["req_id"]: r for r in coverage["requirements"]}
    pending_keys = {p["key"] for p in pending}

    checks: list[dict] = []
    checks.append(_check("workspace_hidden_before_compose", ws_gone, 1, 1,
                         "" if ws_gone else "workspace_still_visible", "组稿前工作区已改名隐藏"))
    checks.append(_check("package_validate_ok", validation["ok"], 1, 1,
                         "" if validation["ok"] else "package_invalid",
                         f"可用模块 {len(validation.get('available_module_ids') or [])}"))
    checks.append(_check("selection_cement_only",
                         report["selected"] == ["basement.seepage.cement", "basement.handover",
                                                "basement.joint.treatment"]
                         or set(report["selected"]) == {"basement.seepage.cement", "basement.handover",
                                                        "basement.joint.treatment"},
                         len(report["selected"]), 3,
                         "" if "basement.seepage.coating" not in report["selected"] else "coating_selected",
                         f"selected={sorted(report['selected'])}"))
    dup_count = doc_blob.count(escape_typst_literal(SENT_BASE))
    checks.append(_check("duplicate_paragraph_once", dup_count == 1, dup_count, 1,
                         "" if dup_count == 1 else "duplicate_not_once",
                         "重复段只完整呈现一次（D01）"))
    retained = [SENT_BASE, SENT_CURE, SENT_HANDOVER_CHECK]
    retained_hit = sum(1 for s in retained
                       if escape_typst_literal(s) in doc_blob and escape_typst_literal(s) in vis_blob)
    checks.append(_check("retained_sentences_both_modes", retained_hit == len(retained),
                         retained_hit, len(retained),
                         "" if retained_hit == len(retained) else "retained_missing",
                         "原句两模式一致保留"))
    old_hits = sum(doc_blob.count(o) + vis_blob.count(o) for o in OLD_SENTINELS)
    internal_texts = _read_texts_under(out / "internal", (".json",))
    old_hits += sum(t.count(o) for t in internal_texts for o in OLD_SENTINELS)
    checks.append(_check("old_values_zero", old_hits == 0, 1, 1,
                         "" if old_hits == 0 else "old_value_leaked",
                         "旧哨兵值在正文/图册/内部报告为零（D02）"))
    checks.append(_check("pending_inline_no_old_value",
                         pending_keys == {"penetration_mm", "joint_width_mm"}
                         and "【待核：渗透深度】" in doc_blob and "【待核：后浇带缝宽】" in doc_blob,
                         len(pending_keys & {"penetration_mm", "joint_width_mm"}), 2,
                         "" if pending_keys == {"penetration_mm", "joint_width_mm"} else "pending_mismatch",
                         f"pending={sorted(pending_keys)}"))
    gap_ok = (by_req["REQ-MISSING"]["status"] == "gap"
              and any(g["req_id"] == "REQ-MISSING" and g["code"] == "no_matching_module" for g in gaps)
              and "\n= 幕墙安装" not in doc_blob)
    checks.append(_check("missing_requirement_gap_no_fabrication", gap_ok, 1, 1,
                         "" if gap_ok else "gap_not_recorded", "缺项进缺口表、不编造正文"))
    fig_ok = (by_req["REQ-SEEP"]["status"] == "mandatory_partial"
              and "指定图表待补" in doc_blob and "底板防渗节点大样图" in doc_blob)
    checks.append(_check("missing_figure_partial", fig_ok, 1, 1,
                         "" if fig_ok else "figure_gap_not_partial", "缺指定图表记部分响应"))
    checks.append(_check("typst_syntax_as_text",
                         SENT_D11 in (hidden_ws / "modules" / "basement.seepage.cement" / "body.md").read_text(encoding="utf-8")
                         and "\\#include" in doc_blob and "\\u{24}" in doc_blob,
                         1, 1, "", "历史 Typst 语法原样存正文、转义为文本（D11）"))
    neg = compare_paragraphs(NEG_PROHIBIT, NEG_ALLOW)
    checks.append(_check("negation_pair_not_merged", neg.get("merge_allowed") is False, 1, 1,
                         "" if neg.get("merge_allowed") is False else "negation_merged",
                         f"similarity={neg.get('similarity')}（D01）"))

    # 仓外编译（双模式源工程复制后只用 typst）。
    ext_doc = _compile_external(out / "source" / "document", work / "ext-a-doc", work)
    ext_vis = _compile_external(out / "source" / "visual", work / "ext-a-vis", work)
    details: dict = {"selected": sorted(report["selected"])}
    for label, ext, size in (("document", ext_doc, (595.28, 841.89)),
                             ("visual", ext_vis, (960.0, 540.0))):
        if not ext["ok"]:
            if ext.get("code") == "typst_missing":
                checks.append(_skipped_check(f"external_compile_{label}", "typst_missing", ext["detail"]))
            else:
                checks.append(_check(f"external_compile_{label}", False, 0, 1,
                                     ext.get("code", "compile_failed"), ext.get("detail", "")))
            continue
        details[label] = {"pages": ext["pages"], "width_pt": ext["width_pt"],
                          "height_pt": ext["height_pt"]}
        size_ok = abs(ext["width_pt"] - size[0]) < 1.0 and abs(ext["height_pt"] - size[1]) < 1.0
        checks.append(_check(f"external_compile_{label}", ext["pages"] >= 2 and size_ok,
                             ext["pages"], ext["pages"],
                             "" if size_ok else "page_size_mismatch",
                             f"{label} {ext['pages']} 页 {ext['width_pt']}x{ext['height_pt']}pt"))
        key_ok = _norm(SENT_BASE) in _norm(ext["text"]) and _norm(SENT_COAT_1) not in _norm(ext["text"])
        checks.append(_check(f"pdf_key_text_{label}", key_ok, 1, 1,
                             "" if key_ok else "pdf_key_text_missing",
                             "PDF 含保留原句且无互斥工法句"))
        checks.append(_check(f"pdf_d11_literal_{label}",
                             "#include" in ext["text"] and _norm(SENT_CURE) in _norm(ext["text"]), 1, 1,
                             "", "PDF 中 Typst 语法为字面文本"))

    # 编译后页码回填（inline 页码进 coverage）。
    try:
        filled = compile_and_backfill(out)
        filled_by = {r["req_id"]: r for r in filled["requirements"]}
        page_ok = bool(filled_by["REQ-SEEP"]["pages"].get("document")) and bool(
            filled_by["REQ-SEEP"]["pages"].get("visual")) and filled_by["REQ-MISSING"]["pages"] == {
            "document": [], "visual": []}
        checks.append(_check("page_backfill_inline", page_ok, 1, 1,
                             "" if page_ok else "page_backfill_missing",
                             f"page_counts={filled['summary'].get('page_counts')}"))
        details["page_counts"] = filled["summary"].get("page_counts")
        details["seep_pages"] = filled_by["REQ-SEEP"]["pages"]
    except ComposeError as exc:
        if exc.code == "typst_missing":
            checks.append(_skipped_check("page_backfill_inline", exc.code, "未找到 typst"))
        else:
            checks.append(_check("page_backfill_inline", False, 0, 1, exc.code, _scrub(str(exc), work)))

    # D06：调换章节顺序后图册页码重新定位（视觉模式逐页，两变体互换先后）。
    try:
        swap_pages = {}
        for label, order in (("seep_first", ["REQ-SEEP", "REQ-JOINT"]),
                             ("joint_first", ["REQ-JOINT", "REQ-SEEP"])):
            req = blind_request("visual", include_missing=False)
            req["requirements"] = [r for r in req["requirements"] if r["req_id"] in order]
            req["chapters"] = [{"title": f"章·{rid}", "req_ids": [rid]} for rid in order]
            _compose_from_package(req, library, work / f"swap-{label}")
            filled = compile_and_backfill(work / f"swap-{label}")
            swap_pages[label] = {r["req_id"]: (r["pages"].get("visual") or []) for r in filled["requirements"]}
        d06_ok = (min(swap_pages["seep_first"]["REQ-SEEP"]) < min(swap_pages["seep_first"]["REQ-JOINT"])
                  and min(swap_pages["joint_first"]["REQ-JOINT"]) < min(swap_pages["joint_first"]["REQ-SEEP"]))
        checks.append(_check("d06_chapter_swap_relocates_pages", d06_ok, 1, 1,
                             "" if d06_ok else "d06_pages_not_relocated", f"{swap_pages}"))
        details["d06_swap_pages"] = swap_pages
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, ComposeError) and exc.code == "typst_missing":
            checks.append(_skipped_check("d06_chapter_swap_relocates_pages", exc.code, "未找到 typst"))
        else:
            checks.append(_check("d06_chapter_swap_relocates_pages", False, 0, 1, "d06_failed",
                                 _scrub(str(exc), work)[:300]))

    pkg_after = _tree_hashes(library)
    checks.append(_check("package_hashes_stable_after_compose", pkg_after == pkg_hashes_before, 1, 1,
                         "" if pkg_after == pkg_hashes_before else "package_mutated",
                         f"模块文件 {len(pkg_after)}"))
    scan_texts = (_read_texts_under(out, (".typ", ".json", ".md"))
                  + _read_texts_under(release, (".md", ".json")))
    hits = _scan_texts(scan_texts, str(work), *SECRET_TOKENS)
    checks.append(_check("no_private_path_leak", hits == 0, 1, 1,
                         "" if hits == 0 else "private_path_leaked",
                         f"扫描文件 {len(scan_texts)} 命中 {hits}"))
    details["package_files_before"] = len(pkg_hashes_before)
    return _result("A", "断源盲验（私有包双模式组稿与仓外编译）", checks, details=details,
                   evidence="caseA/out-a + ext-a-doc/ext-a-vis")


# ---------------------------------------------------------------------------
# 案例 B：断源（干净复制 + 改名隐藏 + 访问记录）
# ---------------------------------------------------------------------------


def case_b(work: Path) -> dict:
    work = _fresh_dir(Path(work))
    ws = build_blind_workspace(work / "ws-b")
    source_root = work / "source-root-b"
    source_root.mkdir(parents=True)
    (source_root / "历史稿哨兵.txt").write_text(
        "旧专有值：" + "、".join(OLD_SENTINELS), encoding="utf-8")
    library = work / "lib-b"
    _build_package(ws, library)
    release = library / "releases" / PACKAGE_VERSION
    copied = work / "clean-lib"
    shutil.copytree(library, copied)
    copied_release = copied / "releases" / PACKAGE_VERSION
    copied_hashes_before = _tree_hashes(copied)
    ws_hashes_before = _tree_hashes(ws)

    hidden = work / "hidden-b"
    hidden.mkdir(parents=True)
    hidden_ws = hidden / "ws-b-hidden"
    hidden_source = hidden / "source-root-b-hidden"
    hidden_lib = hidden / "lib-b-hidden"
    ws.rename(hidden_ws)
    source_root.rename(hidden_source)
    library.rename(hidden_lib)
    gone = not ws.exists() and not source_root.exists() and not library.exists()

    _install_audit()
    prefixes = [str(p).lower() + os.sep for p in (ws, source_root, library,
                                                   hidden_ws, hidden_source, hidden_lib)]
    # 注意：前缀须为隐藏前原路径与隐藏后路径；compose 只应读 copied。
    _AUDIT["prefixes"] = prefixes
    _AUDIT["hits"] = []
    _AUDIT["active"] = True
    try:
        rebuilt = rebuild_catalog(copied_release)
        out = work / "out-b"
        report = _compose_from_package(blind_request("both"), copied, out)
    finally:
        _AUDIT["active"] = False
    audit_hits = list(_AUDIT["hits"])

    checks: list[dict] = []
    checks.append(_check("old_roots_hidden", gone, 1, 1,
                         "" if gone else "old_root_visible", "原工作区/来源根/原库均已改名"))
    checks.append(_check("rebuild_catalog_from_copy",
                         rebuilt.get("available_module_ids") is not None
                         and len(rebuilt.get("available_module_ids") or []) == 4,
                         len(rebuilt.get("available_module_ids") or []), 4,
                         "" if len(rebuilt.get("available_module_ids") or []) == 4 else "rebuild_incomplete",
                         f"package={rebuilt.get('package_version')} kind={rebuilt.get('package_kind')}"))
    checks.append(_check("compose_from_copied_package",
                         report["coverage"]["source"].get("kind") == "package"
                         and set(report["selected"]) == {"basement.seepage.cement", "basement.handover",
                                                         "basement.joint.treatment"},
                         len(report["selected"]), 3,
                         "" if report["coverage"]["source"].get("kind") == "package" else "source_not_package",
                         f"source={report['coverage']['source']}"))
    checks.append(_check("old_path_access_count_zero", len(audit_hits) == 0, 0, 0 if audit_hits else 1,
                         "" if not audit_hits else "old_path_accessed",
                         f"隐藏路径 open 访问 {len(audit_hits)} 次"))
    # 上一检查分子分母口径：0 命中记 1/1。
    checks[-1]["numerator"], checks[-1]["denominator"] = 1, 1
    hashes_ok = _tree_hashes(copied) == copied_hashes_before and _tree_hashes(hidden_ws) == ws_hashes_before
    checks.append(_check("hashes_unchanged_disconnect", hashes_ok, 1, 1,
                         "" if hashes_ok else "hash_changed", "断源前后包与隐藏工作区哈希不变"))
    doc_blob = _typ_blob(out / "source" / "document" / "chapters")
    checks.append(_check("blind_texts_present_after_disconnect", escape_typst_literal(SENT_CURE) in doc_blob,
                         1, 1, "", "断源后仍生成盲验正文"))
    ext_doc = _compile_external(out / "source" / "document", work / "ext-b-doc", work)
    ext_vis = _compile_external(out / "source" / "visual", work / "ext-b-vis", work)
    details: dict = {"audit_hits": len(audit_hits), "available": rebuilt.get("available_module_ids")}
    for label, ext in (("document", ext_doc), ("visual", ext_vis)):
        if not ext["ok"]:
            if ext.get("code") == "typst_missing":
                checks.append(_skipped_check(f"external_compile_{label}", "typst_missing", ext["detail"]))
            else:
                checks.append(_check(f"external_compile_{label}", False, 0, 1,
                                     ext.get("code", "compile_failed"), ext.get("detail", "")))
            continue
        details[label] = {"pages": ext["pages"], "width_pt": ext["width_pt"], "height_pt": ext["height_pt"]}
        checks.append(_check(f"external_compile_{label}", ext["pages"] >= 2, ext["pages"], ext["pages"],
                             "", f"{label} {ext['pages']} 页"))
    scan_texts = _read_texts_under(out, (".typ", ".json", ".md"))
    hits = _scan_texts(scan_texts, str(work), *SECRET_TOKENS)
    checks.append(_check("no_private_path_leak", hits == 0, 1, 1,
                         "" if hits == 0 else "private_path_leaked", f"命中 {hits}"))
    return _result("B", "断源再编（干净复制/改名隐藏/访问零命中）", checks, details=details,
                   evidence="caseB/clean-lib + out-b")


# ---------------------------------------------------------------------------
# 案例 C：修订冲突（补遗换材料/删要求 + 人工段分类处理）
# ---------------------------------------------------------------------------


def _patch_typ_tree(root: Path, old: str, new: str) -> int:
    count = 0
    for p in sorted(Path(root).rglob("*.typ")):
        text = p.read_text(encoding="utf-8")
        if old in text:
            count += text.count(old)
            p.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
    return count


def case_c(work: Path) -> dict:
    work = _fresh_dir(Path(work))
    ws = build_blind_workspace(work / "ws-c")
    library = work / "lib-c"
    _build_package(ws, library)
    out1 = work / "out-c-v1"
    v1 = _compose_from_package(blind_request("both"), library, out1)
    base_bound = dict(v1["bound_blocks"])

    # 人工编辑（验收层模拟 5.3）：无关段 handover/b03 仅手改；受影响段
    # cement/b02 同时被补遗替换（双方均变化 → 冲突，旧段退出交付正文）。
    manual_handover = SENT_HANDOVER_CHECK + MANUAL_KEEP_SENTINEL
    base_cement_b02 = base_bound.get("basement.seepage.cement/b02", SENT_APPLY_PARAM)
    manual_cement = base_cement_b02 + MANUAL_CONFLICT_SENTINEL
    manual = {"basement.handover/b03": manual_handover,
              "basement.seepage.cement/b02": manual_cement}

    # 补遗后请求：材料体系换聚氨酯（涂膜分支），删除后浇带整条要求。
    out2 = work / "out-c-v2"
    v2_req = blind_request("both", material="coating", include_joint=False, include_missing=False)
    v2 = _compose_from_package(v2_req, library, out2)
    new_bound = dict(v2["bound_blocks"])

    # 仅手改段原样保留：把人工段落回写到新稿对应块（两模式源文件同步）。
    patch_old = escape_typst_literal(SENT_HANDOVER_CHECK)
    patch_new = escape_typst_literal(manual_handover)
    doc_patches = _patch_typ_tree(out2 / "source" / "document", patch_old, patch_new)
    vis_patches = _patch_typ_tree(out2 / "source" / "visual", patch_old, patch_new)

    # 内部差异表：逐块分类（未手改可更新/仅手改保留/双方变化并列/删除退出正文）。
    rows: list[dict] = []
    for qualified in sorted(set(base_bound) | set(new_bound) | set(manual)):
        base_t, new_t, man_t = base_bound.get(qualified), new_bound.get(qualified), manual.get(qualified)
        if man_t is not None and new_t is None:
            kind, disp = "both_changed_deleted", "移入内部差异稿，退出交付正文（D12）"
        elif qualified.startswith("basement.joint.treatment") and new_t is None:
            kind, disp = "deleted_by_addendum", "补遗删除要求，退出交付正文"
        elif man_t is not None and new_t == base_t:
            kind, disp = "manual_only_preserved", "仅人工修改，原样保留"
        elif new_t is None:
            kind, disp = "removed", "退出交付正文"
        elif base_t is None:
            kind, disp = "added_by_addendum", "补遗新增工法块"
        elif new_t == base_t:
            kind, disp = "unchanged", "未受影响，不变"
        else:
            kind, disp = "replaced", "按补遗更新"
        rows.append({"qualified_id": qualified, "kind": kind, "disposition": disp,
                     "base_snippet": (base_t or "")[:60], "new_snippet": (new_t or "")[:60],
                     # 人工稿全文入内部差异表（并列差异须可核对被删旧段原文）。
                     "manual_snippet": (man_t or "")})
    diff_doc = {"format": "s27-difference-table", "format_version": "1.0",
                "base_bound_blocks": len(base_bound), "new_bound_blocks": len(new_bound),
                "manual_edits": sorted(manual), "rows": rows}
    (out2 / "internal" / "s27-difference.json").write_text(
        json.dumps(diff_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    md_lines = ["# S27 修订差异表（内部）", "",
                "补遗：材料体系替换为聚氨酯涂膜；删除后浇带要求。人工修改两处段落见下表。", ""]
    for row in rows:
        md_lines.append(f"- `{row['qualified_id']}`：{row['kind']} — {row['disposition']}")
        if row.get("manual_snippet"):
            md_lines.append(f"  - 人工稿：{row['manual_snippet']}")
        if row.get("base_snippet"):
            md_lines.append(f"  - 上次生成稿：{row['base_snippet']}")
    (out2 / "internal" / "s27-difference.md").write_text("\n".join(md_lines) + "\n",
                                                        encoding="utf-8", newline="\n")

    doc_blob = _typ_blob(out2 / "source" / "document")
    vis_blob = _typ_blob(out2 / "source" / "visual")
    coverage2 = json.loads((out2 / "internal" / "coverage.json").read_text(encoding="utf-8"))
    kinds_present = {r["kind"] for r in rows}
    cement_gone = (escape_typst_literal(SENT_CURE) not in doc_blob
                   and escape_typst_literal(SENT_CURE) not in vis_blob
                   and "basement.seepage.cement/b02" not in new_bound)
    joint_gone = (escape_typst_literal(SENT_JOINT_1) not in doc_blob
                  and all(r["req_id"] != "REQ-JOINT" for r in coverage2["requirements"]))
    unaffected = all(base_bound.get(q) == new_bound.get(q) for q in
                     ("basement.handover/b01", "basement.handover/b02"))
    checks = [
        _check("addendum_new_method_selected",
               "basement.seepage.coating" in v2["selected"] and "basement.seepage.cement" not in v2["selected"],
               len(v2["selected"]), 2, "", f"selected={sorted(v2['selected'])}"),
        _check("old_method_removed_everywhere", cement_gone, 1, 1,
               "" if cement_gone else "old_method_present", "旧水泥基做法正文/图册/coverage 为零"),
        _check("deleted_requirement_removed", joint_gone, 1, 1,
               "" if joint_gone else "deleted_req_present", "补遗删除的后浇带要求退出正文"),
        _check("new_method_present", escape_typst_literal(SENT_COAT_1) in doc_blob
               and escape_typst_literal(SENT_COAT_1) in vis_blob, 1, 1, "", "新涂膜做法两模式呈现"),
        _check("manual_only_paragraph_preserved",
               MANUAL_KEEP_SENTINEL in _norm(doc_blob) or MANUAL_KEEP_SENTINEL in doc_blob
               and doc_patches >= 1 and vis_patches >= 1,
               (doc_patches > 0) + (vis_patches > 0), 2,
               "" if doc_patches >= 1 and vis_patches >= 1 else "manual_edit_lost",
               f"回写 doc={doc_patches} vis={vis_patches}"),
        _check("conflict_in_difference_table",
               "both_changed_deleted" in kinds_present
               and "manual_only_preserved" in kinds_present
               and "deleted_by_addendum" in kinds_present
               and MANUAL_CONFLICT_SENTINEL not in doc_blob and MANUAL_CONFLICT_SENTINEL not in vis_blob,
               len(kinds_present & {"both_changed_deleted", "manual_only_preserved",
                                    "deleted_by_addendum"}), 3,
               "" if "both_changed_deleted" in kinds_present else "conflict_not_recorded",
               f"kinds={sorted(kinds_present)}"),
        _check("unaffected_chapters_unchanged", unaffected, 1, 1,
               "" if unaffected else "unaffected_changed", "交接块未受补遗影响（人工块除外）保持一致"),
    ]
    ext_doc = _compile_external(out2 / "source" / "document", work / "ext-c-doc", work)
    ext_vis = _compile_external(out2 / "source" / "visual", work / "ext-c-vis", work)
    details: dict = {"doc_patches": doc_patches, "vis_patches": vis_patches,
                     "difference_kinds": sorted(kinds_present),
                     "v1_blocks": len(base_bound), "v2_blocks": len(new_bound)}
    for label, ext in (("document", ext_doc), ("visual", ext_vis)):
        if not ext["ok"]:
            if ext.get("code") == "typst_missing":
                checks.append(_skipped_check(f"external_compile_{label}", "typst_missing", ext["detail"]))
            else:
                checks.append(_check(f"external_compile_{label}", False, 0, 1,
                                     ext.get("code", "compile_failed"), ext.get("detail", "")))
            continue
        details[label] = {"pages": ext["pages"], "width_pt": ext["width_pt"], "height_pt": ext["height_pt"]}
        pdf_ok = (_norm(SENT_COAT_1) in _norm(ext["text"])
                  and _norm(SENT_CURE) not in _norm(ext["text"])
                  and _norm(SENT_JOINT_1) not in _norm(ext["text"]))
        checks.append(_check(f"pdf_addendum_effect_{label}", pdf_ok, 1, 1,
                             "" if pdf_ok else "pdf_stale_method",
                             "PDF 新工法在、旧工法与已删要求不在"))
    return _result("C", "修订冲突（补遗替换/删除 + 人工段保留与差异表）", checks, details=details,
                   evidence="caseC/out-c-v1 + out-c-v2/internal/s27-difference.json")


# ---------------------------------------------------------------------------
# 案例 D：撤销/回退
# ---------------------------------------------------------------------------


def case_d(work: Path) -> dict:
    work = _fresh_dir(Path(work))
    ws = build_blind_workspace(work / "ws-d")
    library = work / "lib-d"
    _build_package(ws, library, "1.0.0")
    _build_package(ws, library, "1.1.0")
    current = json.loads((library / "current.json").read_text(encoding="utf-8"))
    lock = {"project_id": "s27-blind-project",
            "modules": [{"module_id": "basement.seepage.cement"}],
            "locked_package_version": "1.1.0"}
    out_before = work / "out-d-before"
    before = _compose_from_package(blind_request("both", include_missing=False), library, out_before)
    coverage_before_hash = hashlib.sha256(
        (out_before / "internal" / "coverage.json").read_bytes()).hexdigest()
    checks: list[dict] = []
    checks.append(_check("two_versions_built", current.get("package_version") == "1.1.0", 1, 1,
                         "", "current 指向 1.1.0"))
    checks.append(_check("cement_present_before_revoke",
                         "basement.seepage.cement" in before["selected"], 1, 1, "",
                         "撤销前组稿含水泥基模块"))

    revoked = revoke_module(library, "basement.seepage.cement",
                            "合成验收撤销：来源授权状态变化（合成原因）", projects=[lock])
    catalog = json.loads((library / "releases" / "1.1.0" / "catalog.json").read_text(encoding="utf-8"))
    validation = validate_release(library / "releases" / "1.1.0")
    checks.append(_check("revoked_out_of_catalog",
                         "basement.seepage.cement" not in catalog["available_module_ids"]
                         and "basement.seepage.cement" in catalog["revoked_module_ids"]
                         and validation["ok"], 1, 1,
                         "" if validation["ok"] else "validate_failed_after_revoke",
                         f"revoked={catalog['revoked_module_ids']}"))
    affected_ids = {p.get("project_id") for p in revoked.get("affected_projects") or []}
    checks.append(_check("affected_project_reported", "s27-blind-project" in affected_ids, 1, 1,
                         "" if "s27-blind-project" in affected_ids else "affected_project_missing",
                         f"affected={sorted(str(x) for x in affected_ids)}"))
    out_after = work / "out-d-after"
    after = _compose_from_package(blind_request("both", include_missing=False), library, out_after)
    cov_after = json.loads((out_after / "internal" / "coverage.json").read_text(encoding="utf-8"))
    seep_after = next(r for r in cov_after["requirements"] if r["req_id"] == "REQ-SEEP")
    checks.append(_check("revoked_module_not_recomposed",
                         "basement.seepage.cement" not in after["selected"]
                         and seep_after["status"] in ("mandatory_gap", "gap"),
                         1, 1, "" if "basement.seepage.cement" not in after["selected"] else "revoked_reused",
                         f"REQ-SEEP={seep_after['status']}"))
    old_hash_stable = hashlib.sha256(
        (out_before / "internal" / "coverage.json").read_bytes()).hexdigest() == coverage_before_hash
    checks.append(_check("old_draft_retained_and_flagged", old_hash_stable, 1, 1, "",
                         "旧稿文件保留不变，失效由撤销报告标记（不删原件）"))

    rolled = rollback_release(library, "1.0.0", projects=[lock])
    current_after = json.loads((library / "current.json").read_text(encoding="utf-8"))
    checks.append(_check("rollback_to_old_version",
                         current_after.get("package_version") == "1.0.0"
                         and rolled.get("rolled_back") is True, 1, 1, "",
                         f"from={rolled.get('from_version')} to={rolled.get('target_version')}"))
    checks.append(_check("rollback_keeps_revocation",
                         "basement.seepage.cement" in (rolled.get("applied_revocations") or [])
                         and "basement.seepage.cement" not in (rolled.get("available_module_ids") or []),
                         1, 1, "" if "basement.seepage.cement" in (rolled.get("applied_revocations") or []) else "revoked_reenabled",
                         "回退后撤销仍生效，不能重新启用"))
    out_rb = work / "out-d-rollback"
    rb = _compose_from_package(blind_request("both", include_missing=False), library, out_rb)
    checks.append(_check("rollback_compose_excludes_revoked",
                         "basement.seepage.cement" not in rb["selected"], 1, 1,
                         "" if "basement.seepage.cement" not in rb["selected"] else "revoked_reenabled",
                         "回退版本组稿仍排除被撤销模块"))
    details = {"revoked_at_version": "1.1.0", "rolled_back_to": "1.0.0",
               "affected_projects": sorted(str(x) for x in affected_ids),
               "applied_revocations_after_rollback": rolled.get("applied_revocations")}
    return _result("D", "撤销/回退（引用失效且回退不重启用）", checks, details=details,
                   evidence="caseD/lib-d reports/revocation + current.json")


# ---------------------------------------------------------------------------
# 案例 E：私有隔离
# ---------------------------------------------------------------------------


def _evil_workspace(ws: Path, dest: Path, mutate) -> Path:
    shutil.copytree(ws, dest)
    mutate(dest)
    return dest


def _build_error_codes(fn) -> tuple[bool, list[str]]:
    try:
        fn()
    except PackageError as exc:
        codes: list[str] = []
        for err in (exc.details or {}).get("errors") or []:
            if isinstance(err, dict) and err.get("code"):
                codes.append(str(err["code"]))
        return False, codes or [exc.code]
    except Exception as exc:  # noqa: BLE001
        return False, [type(exc).__name__]
    return True, []


def case_e(work: Path) -> dict:
    work = _fresh_dir(Path(work))
    ws = build_blind_workspace(work / "ws-e")
    checks: list[dict] = []

    pub_lib = work / "lib-e-public"
    ok, codes = _build_error_codes(lambda: _build_package(ws, pub_lib, PACKAGE_VERSION, "public_synthetic"))
    pub_ok = ok and validate_release(pub_lib / "releases" / PACKAGE_VERSION)["ok"]
    checks.append(_check("public_synthetic_baseline_ok", pub_ok, 1, 1,
                         "" if pub_ok else "public_baseline_failed", f"codes={codes}"))

    def _mut_source_id(dest: Path) -> None:
        meta_path = dest / "modules" / "basement.seepage.cement" / "meta.json"
        doc = json.loads(meta_path.read_text(encoding="utf-8"))
        doc["blocks"][0]["sources"][0]["source_id"] = SECRET_SOURCE_ID
        meta_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")

    def _mut_abs_path(dest: Path) -> None:
        body = dest / "modules" / "basement.seepage.cement" / "body.md"
        body.write_text(body.read_text(encoding="utf-8") + "\n" + ABS_SECRET + "\n",
                        encoding="utf-8", newline="\n")

    def _mut_marker(dest: Path) -> None:
        body = dest / "modules" / "basement.seepage.cement" / "body.md"
        body.write_text(body.read_text(encoding="utf-8") + "\n" + SECRET_NOTE_TOKEN + " 不应公开\n",
                        encoding="utf-8", newline="\n")

    def _mut_asset(dest: Path) -> None:
        assets = dest / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "diagram.svg").write_bytes(b"<svg>synthetic diagram</svg>\n")

    def _mut_provenance(dest: Path) -> None:
        (dest / "provenance.json").write_text(json.dumps(
            {"synthetic": False,
             "sources": [{"source_id": _source_id("cement-a")}]}, ensure_ascii=False),
            encoding="utf-8", newline="\n")

    injections = [
        ("reject_private_source_id", _mut_source_id, "public_private_source_id"),
        ("reject_absolute_path", _mut_abs_path, "abs_path_forbidden"),
        ("reject_private_marker", _mut_marker, "public_private_marker"),
        ("reject_binary_asset", _mut_asset, "public_asset_forbidden"),
        ("reject_nonsynthetic_provenance", _mut_provenance, "public_provenance_not_synthetic"),
    ]
    rejected_codes: dict[str, list[str]] = {}
    for index, (name, mutate, expect_code) in enumerate(injections, 1):
        evil = _evil_workspace(ws, work / f"evil-{index}", mutate)
        ok2, codes2 = _build_error_codes(
            lambda evil=evil, index=index: _build_package(
                evil, work / f"lib-evil-{index}", f"9.0.{index}", "public_synthetic"))
        rejected_codes[name] = codes2
        hit = (not ok2) and (expect_code in codes2 or codes2 == ["build_validation_failed"])
        checks.append(_check(name, hit, 1, 1,
                             "" if hit else "injection_not_rejected",
                             f"codes={codes2} expect={expect_code}"))

    # 期望私有包却指向公开合成包：fail-closed（D10）。
    mismatch_code = ""
    try:
        req = blind_request("document")
        req["source"] = {"package": str(pub_lib), "expected_kind": "private"}
        compose(req, work / "out-e-mismatch")
    except ComposeError as exc:
        mismatch_code = exc.code
    checks.append(_check("kind_mismatch_fail_closed", mismatch_code == "package_kind_mismatch", 1, 1,
                         "" if mismatch_code == "package_kind_mismatch" else "kind_mismatch_not_blocked",
                         f"code={mismatch_code}"))

    # Git 跟踪差异扫描（秘密哨兵不得出现在已跟踪变更中）。
    git_text = ""
    git_ok = True
    for args in (["diff", "--no-color", "--no-ext-diff", "--text", "-U0"],
                 ["diff", "--cached", "--no-color", "--no-ext-diff", "--text", "-U0"],
                 ["status", "--porcelain=v1", "--untracked-files=all"]):
        try:
            proc = subprocess.run(["git", "-C", str(_REPO_ROOT), *args], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=120)
            if proc.returncode != 0:
                git_ok = False
                break
            git_text += (proc.stdout or "") + "\n"
        except Exception:  # noqa: BLE001
            git_ok = False
            break
    if git_ok:
        git_hits = sum(git_text.count(tok) for tok in SECRET_TOKENS) + git_text.count(str(work))
        checks.append(_check("git_diff_scan_zero", git_hits == 0, 1, 1,
                             "" if git_hits == 0 else "git_leak",
                             f"扫描字符 {len(git_text)} 命中 {git_hits}"))
    else:
        checks.append(_skipped_check("git_diff_scan_zero", "git_unavailable", "git 不可用"))

    example_texts: list[str] = []
    for sub in ("examples/distill-roof/expected", "examples/compose-sample/output",
                "examples/distill-package"):
        example_texts.extend(_read_texts_under(_REPO_ROOT / sub, (".json", ".md", ".typ", ".txt")))
    ex_hits = sum(t.count(tok) for t in example_texts for tok in SECRET_TOKENS)
    checks.append(_check("public_examples_scan_zero", ex_hits == 0, len(example_texts), max(len(example_texts), 1),
                         "" if ex_hits == 0 else "example_leak",
                         f"扫描文件 {len(example_texts)} 命中 {ex_hits}"))
    gen_texts = (_read_texts_under(pub_lib, (".json", ".md"))
                 + _read_texts_under(ws, (".json", ".md")))
    gen_hits = _scan_texts(gen_texts, str(work), *SECRET_TOKENS)
    checks.append(_check("generated_outputs_scan_zero", gen_hits == 0, 1, 1,
                         "" if gen_hits == 0 else "output_leak", f"扫描文件 {len(gen_texts)} 命中 {gen_hits}"))
    details = {"rejected_codes": rejected_codes, "kind_mismatch_code": mismatch_code,
               "example_files_scanned": len(example_texts)}
    return _result("E", "私有隔离（公开包拒绝注入 + 泄漏扫描）", checks, details=details,
                   evidence="caseE/lib-e-public + evil 注入副本（未入报告）")


# ---------------------------------------------------------------------------
# 人工项（pending_human）与报告
# ---------------------------------------------------------------------------


def pending_human_result() -> dict:
    checks = [
        _check("human_visual_signoff", False, 0, 1, "pending_human_visual",
               "逐页视觉签认未执行：需人工逐页复核两模式 PDF"),
        _check("expert_technical_review", False, 0, 1, "pending_human_review",
               "专家复核未执行：需真实工程专家复核工法适用性"),
        _check("real_project_blind_review", False, 0, 1, "pending_human_blind",
               "真实项目盲验未执行：本批仅合成盲验，不冒充真实项目结论"),
    ]
    return {
        "id": "H", "name": "人工签认/专家复核/真实项目盲验",
        "status": "pending_human", "numerator": 0, "denominator": 3,
        "checks": checks,
        "codes": ["pending_human_visual", "pending_human_review", "pending_human_blind"],
        "evidence": "", "details": {"note": "如实单列待人工，不生成假记录"},
    }


_CASE_FUNCS = {"A": case_a, "B": case_b, "C": case_c, "D": case_d, "E": case_e}
_CASE_NAMES = {
    "A": "断源盲验（私有包双模式组稿与仓外编译，含 D01/D02/D06/D11）",
    "B": "断源再编（干净复制/改名隐藏/访问零命中，含 D03）",
    "C": "修订冲突（补遗替换/删除 + 人工段保留与差异表，含 D12）",
    "D": "撤销/回退（引用失效且回退不重启用，含 D04）",
    "E": "私有隔离（公开包拒绝注入 + 泄漏扫描，含 D08/D10）",
}

# D01–D12 覆盖映射：S27 新证据 / 既有测试引用（不重复造轮子）。
D_COVERAGE = [
    ("D01", "重复正文一次 + 否定句不合并", "S27 案例 A（duplicate_paragraph_once / negation_pair_not_merged）+ test_distill_modules/test_s23_three_pilots 既有"),
    ("D02", "旧值不入正文、待核内联", "S27 案例 A（old_values_zero / pending_inline_no_old_value）"),
    ("D03", "改名/离线/同长同时间改文", "S27 案例 B（改名隐藏重建）+ 同长改文哈希检测见 test_s27_acceptance；既有 test_s25_package"),
    ("D04", "资产损坏/模块撤销与回退隔离", "S27 案例 D + 既有 test_s25_package"),
    ("D05", "来源删除/证据驳回强制失效", "既有 test_s20_acceptance/test_s22a_baseline（S27 不重复实现，仅矩阵引用）"),
    ("D06", "章节调换页码重定位", "S27 案例 A（d06_chapter_swap_relocates_pages）+ test_s26_compose 既有"),
    ("D07", "缺图/字体/超长表定位", "S27 案例 A 缺图部分响应 + 既有 test_s24_album/test_s26_compose"),
    ("D08", "旧名藏表格/图注/元数据/图片", "S27 案例 E 扫描 + 案例 A 哨兵清零；图片文字未核实项见报告限制"),
    ("D09", "失败保留手工文件与上次版本", "test_s27_acceptance 新增用例 + 既有 test_s25_package/test_s22a_baseline"),
    ("D10", "缺私有包不得以样例填充", "S27 案例 E（kind_mismatch_fail_closed）+ 既有 test_s26_compose"),
    ("D11", "Typst 语法当文本", "S27 案例 A（typst_syntax_as_text / pdf_d11_literal）"),
    ("D12", "同段修订/补遗删除锁定内容", "S27 案例 C（差异表 both_changed_deleted）"),
]


def render_report_markdown(report: dict) -> str:
    lines = [
        "# S27 综合验收报告（运行器生成，合成范围）",
        "",
        f"- 生成时间（UTC）：{report.get('generated_at')}",
        f"- 范围：S22–S27 合成盲验 A–E；真实项目/人工签认单列 pending。",
        f"- 汇总：{json.dumps(report.get('summary') or {}, ensure_ascii=False)}",
        "",
        "## 案例结果",
        "",
        "| 案例 | 状态 | 分子/分母 | 失败码 | 说明 |",
        "|---|---|---|---|---|",
    ]
    for item in report.get("cases") or []:
        codes = "、".join(item.get("codes") or []) or "—"
        lines.append(f"| {item['id']} {item.get('name', '')} | {item['status']} | "
                     f"{item['numerator']}/{item['denominator']} | {codes} | {item.get('evidence', '')} |")
    lines += ["", "## D01–D12 覆盖", "", "| 编号 | 通过条件 | 证据 |", "|---|---|---|"]
    for code, cond, ev in D_COVERAGE:
        lines.append(f"| {code} | {cond} | {ev} |")
    lines += [
        "",
        "## 未完成/风险",
        "",
        "- 人工逐页视觉签认、专家复核、真实项目盲验：pending_human（见 H 项），不以合成通过替代。",
        "- 案例 C 的三方合并为验收层按任务书 5.3 规则演示（compose 本体无合并入口），差异表落盘内部目录。",
        "- D08 图片文字/水印核实、D07 图册整页工程图可读性需人工视觉项，本运行器只做文本/元数据扫描与缺图定位。",
        "- 字体为系统回退列表；仓外编译页数随字体回退变化，尺寸断言按 A4/16:9 pt 口径。",
        "",
    ]
    return "\n".join(lines)


def run_all(out_dir: Path, items: tuple[str, ...] = CASE_IDS) -> dict:
    out = Path(out_dir).expanduser().absolute()
    if _existing_link_components(out):
        raise ValueError("验收输出目录含链接，拒绝写入")
    out.mkdir(parents=True, exist_ok=True)
    work_root = out / "work"
    results: list[dict] = []
    for case_id in items:
        fn = _CASE_FUNCS[case_id]
        case_work = work_root / f"case-{case_id.lower()}"
        try:
            res = fn(case_work)
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", type(exc).__name__)
            res = _failed_result(case_id, _CASE_NAMES.get(case_id, case_id), str(code),
                                 _scrub(str(exc), case_work, out)[:500], case_work, out)
        results.append(res)
    results.append(pending_human_result())
    summary = {status: 0 for status in RESULT_STATUSES}
    for res in results:
        summary[res["status"]] = summary.get(res["status"], 0) + 1
    typst_version = ""
    typst = shutil.which("typst")
    if typst:
        try:
            proc = subprocess.run([typst, "--version"], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=30)
            typst_version = (proc.stdout or "").strip().splitlines()[0] if proc.stdout else ""
        except Exception:  # noqa: BLE001
            typst_version = ""
    report = {
        "format": "s27-acceptance-report",
        "format_version": "1.0",
        "generated_at": _now_iso(),
        "scope": "S22-S27 synthetic acceptance A-E (no real project data)",
        "environment": {"python": sys.version.split()[0], "platform": sys.platform,
                        "typst": typst_version or "missing"},
        "summary": summary,
        "cases": results,
        "d_coverage": [{"id": c, "condition": cond, "evidence": ev} for c, cond, ev in D_COVERAGE],
    }
    report_text = json.dumps(report, ensure_ascii=False, indent=2)
    report_text = _scrub(report_text, work_root, out)
    report = json.loads(report_text)
    (out / "s27-report.json").write_text(report_text + "\n", encoding="utf-8", newline="\n")
    md = _scrub(render_report_markdown(report), work_root, out)
    (out / "s27-report.md").write_text(md, encoding="utf-8", newline="\n")
    report["out_dir_label"] = "<out>"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S27 综合验收运行器（全合成 A–E，不注册 CLI）")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="运行全部案例 A–E")
    group.add_argument("--items", default="", help="逗号分隔的验收编号，如 A,C")
    parser.add_argument("--out", required=True, help="报告输出目录（应为私有/仓库外目录）")
    parser.add_argument("--allow-repo-out", action="store_true", help="允许输出到仓库内目录（默认拒绝）")
    args = parser.parse_args(argv)
    out = Path(args.out).expanduser()
    try:
        resolved = out.resolve()
    except Exception:
        resolved = out
    if not args.allow_repo_out:
        try:
            resolved.relative_to(_REPO_ROOT.resolve())
        except ValueError:
            pass
        else:
            print("拒绝输出到仓库内目录：请用仓库外私有目录，或显式 --allow-repo-out")
            return 2
    if args.all:
        items = CASE_IDS
    else:
        items = tuple(x.strip().upper() for x in args.items.split(",") if x.strip())
        unknown = [x for x in items if x not in CASE_IDS]
        if unknown or not items:
            print(f"验收编号不合法：{unknown or args.items}（允许：{','.join(CASE_IDS)}）")
            return 2
    if _existing_link_components(out.absolute()):
        print("验收输出目录含链接，拒绝写入")
        return 2
    report = run_all(out, items)
    for res in report["cases"]:
        print(f"{res['id']} {res['status']} {res['numerator']}/{res['denominator']}")
    failed = report["summary"].get("failed", 0)
    print(f"汇总：{json.dumps(report['summary'], ensure_ascii=False)}；报告见 --out 目录 s27-report.json/.md")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
