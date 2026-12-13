#!/usr/bin/env python3
"""S54 技术标实编与导出反例：合成案例实编 + 八项反例阻断实测（只生成内部草稿）。

流程（全部复用既有 API，不重写管线；不调用 Ollama/网络/真实模型）：

1. 私有样本探针：只读 ``%LOCALAPPDATA%\\TenderBlueprint\\index\\index.json``
   清册元数据，寻找「逐件授权标记 + 文字层标记」齐备的可读样本。清册没有
   这两个逐件字段时明确回退合成案例，并在报告里记真实验证待办；
   探针结果只回样本计数与不可逆引用（哈希前缀），不回路径/文件名/原文。
2. 合成实编基线：用仓内公开合成模块工作区 ``examples/distill-roof/expected``
   （load_module_workspace）+ 本脚本内合成 composition request，在私有工作区
   （默认 ``%LOCALAPPDATA%\\TenderBlueprint\\s54`` 或显式临时根）完成要求
   拆解（req_id/原文页码/强制/评分关联）、标准核查（standards_profile 随组稿）、
   选材绑定（参数全部回填）、A4 文字型 + 16:9 图册双模式组稿，可选 Typst
   编译并回填实际页码；逐项对照正文/图册源文本与 coverage 块片段一致性。
3. 反例（逐项记录阻断码、来源页码与输出页码）：
   - 任选「或」全部满足才算响应、「和」只满足一项不得冒充完整响应；
   - 禁止工法：显式指定模块含被禁材料时 mandatory_gap 且正文/图册均不含禁用句；
   - 补遗链：合成项目 10 项→6 项已提交后，再篡改成 9 项（伪造摘录页/分叉旧版）
     必须被 excerpt_not_found / addendum_version_conflict 阻断，叶版本仍为 6；
   - 标准失效：引用已废止条文（GB 50300-2013 第 5.0.8 条）时
     standards_blocked（repealed_clause_cited）；
   - 撤销图源：内容包 revoke_module 撤销 roof.waterproof 后，组稿选材不得
     再包含该模块，对应要求记 mandatory_gap；
   - 摘要变化：篡改 coverage standards digest 后 formal_check 必须以
     standards_binding_stale 阻断（standards_blocked）；
   - 草稿误导出：草稿工作区组稿含 draft_manifest.json 且正式导出闸门
     （quality.export._validate_composition）抛 draft_workspace；
   - 编译失败恢复：Typst 编译失败时上一版输出原样保留（compose 的暂存+交换）。

真实输出仅写私有工作区；仓内不落任何生成物。报告（s54-report.json）写入
私有工作区并经脱敏（仓根/私有根绝对路径替换为类别词）；stdout 只打印脱敏摘要。

用法（仓库根，Git Bash / PowerShell 均可）：

    uv run python scripts/e2e/s54_trial.py            # 不编译 Typst（快）
    uv run python scripts/e2e/s54_trial.py --compile  # 编译双模式并回填页码

退出码：反例全部按预期阻断为 0，否则 2。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.distill.album import load_module_workspace  # noqa: E402
from tenderblueprint.distill.compose import (  # noqa: E402
    ComposeError,
    compose,
    compose_modules,
)
import tenderblueprint.distill.compose as _compose_mod  # noqa: E402
from tenderblueprint.distill.package import build_release, revoke_module  # noqa: E402
from tenderblueprint.requirements.addendum import (  # noqa: E402
    AddendumError,
    apply_addendums,
)
from tenderblueprint.standards.integration import formal_check  # noqa: E402
from tenderblueprint.standards.selector import check_project  # noqa: E402
from tenderblueprint.quality.export import ExportError  # noqa: E402
from tenderblueprint.distill.modules import escape_typst_literal  # noqa: E402
from tenderblueprint.typesetting.delivery import build_check_album_pages  # noqa: E402
from tenderblueprint.workflow.state import init_project  # noqa: E402

SYNTH_WORKSPACE = ROOT / "examples" / "distill-roof" / "expected"
PACKAGE_CREATED_AT = "2026-12-12T00:00:00Z"
# 合成项目画像：仅用于标准核查接口（公开种子标准判定），不含真实项目信息。
GOOD_PROFILE = {
    "project_id": "SYN-S54-DECOR", "lot_id": "LOT-1", "region": "上海",
    "decision_date": "2026-07-01", "disciplines": ["装饰装修"],
    "building_use": "办公楼", "construction_type": "改造",
    "last_checked_at": "2026-12-13",
}
REPEALED_PROFILE = {
    "project_id": "SYN-S54-REPEALED", "lot_id": "LOT-1", "region": "上海",
    "decision_date": "2024-01-01", "disciplines": ["质量验收"],
    "cited_clauses": [{"code": "GB 50300-2013", "clause_no": "5.0.8"}],
}


class TrialError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 路径与脱敏
# ---------------------------------------------------------------------------

def _localappdata() -> Path | None:
    value = os.environ.get("LOCALAPPDATA")
    return Path(value) if value else None


def private_workspace_root(explicit: Path | str | None = None) -> Path:
    """返回私有工作根；默认在 LOCALAPPDATA/TenderBlueprint 下，拒绝仓内路径。"""
    if explicit is not None:
        root = Path(explicit).expanduser().resolve()
    else:
        base = _localappdata()
        root = (base / "TenderBlueprint" / "s54") if base else (Path(tempfile.gettempdir()) / "TenderBlueprint-s54")
    _ensure_private_target(root)
    return root


def _ensure_private_target(root: Path) -> None:
    resolved = root.resolve()
    repo = ROOT.resolve()
    try:
        resolved.relative_to(repo)
    except ValueError:
        pass
    else:
        raise TrialError("unsafe_output", "S54 输出禁止落在仓库内（真实输出只放私有工作区）", {})
    allowed_bases = []
    lad = _localappdata()
    if lad:
        allowed_bases.append((lad / "TenderBlueprint").resolve())
    allowed_bases.append(Path(tempfile.gettempdir()).resolve())
    if not any(_is_within(resolved, b) for b in allowed_bases):
        raise TrialError(
            "unsafe_output",
            "S54 输出根须位于私有工作区（LOCALAPPDATA/TenderBlueprint）或系统临时目录",
            {},
        )


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def sanitize(obj, *secret_roots: Path | str):
    """把报告对象中出现的仓根/私有根绝对路径替换为类别词，不落盘路径原文。"""
    secrets = []
    for root in (ROOT, _localappdata(), *secret_roots):
        if root:
            secrets.append(str(Path(root)))
            secrets.append(str(Path(root)).replace("\\", "/"))
    secrets = sorted({s for s in secrets if len(s) > 3}, key=len, reverse=True)

    def scrub(value):
        if isinstance(value, str):
            out = value
            for secret in secrets:
                out = out.replace(secret, "<private>")
            return out
        if isinstance(value, list):
            return [scrub(v) for v in value]
        if isinstance(value, dict):
            return {str(k): scrub(v) for k, v in value.items()}
        return value

    return scrub(obj)


# ---------------------------------------------------------------------------
# 私有样本探针（只读清册元数据，不开原件、不回路径）
# ---------------------------------------------------------------------------

def probe_real_sample(index_path: Path | str | None = None) -> dict:
    """只读清册元数据寻找「授权 + 文字层」齐备样本；找不到明确回退合成案例。

    清册条目须同时具备：可读状态、文本类扩展名、逐件授权标记
    （authorized/authorization=granted/rights_status=authorized）与文字层标记
    （has_text_layer/text_layer 为真）。任一标记缺失即不算可用样本，
    不打开原件验证（避免在授权未证实时读取真实招标内容）。
    返回计数与不可逆引用，不含绝对/相对路径与文件名。
    """
    if index_path is None:
        lad = _localappdata()
        index_path = (lad / "TenderBlueprint" / "index" / "index.json") if lad else None
    base = {
        "status": "synthetic_fallback",
        "reason": "",
        "entries_total": 0,
        "readable_textual": 0,
        "authorized_with_text_layer": 0,
        "sample_ref": "",
        "real_trial_pending": True,
    }
    if index_path is None or not Path(index_path).is_file():
        return {**base, "reason": "私有清册不可读，未找到可用样本，改跑合成案例（真实验证待办）"}
    try:
        data = json.loads(Path(index_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {**base, "reason": "私有清册解析失败，未找到可用样本，改跑合成案例（真实验证待办）"}
    entries = data.get("entries") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        return {**base, "reason": "私有清册结构异常，未找到可用样本，改跑合成案例（真实验证待办）"}
    textual = {"pdf", "docx", "txt", "md", "markdown"}
    readable = 0
    usable_ref = ""
    usable = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("readable_status") != "readable":
            continue
        if str(entry.get("ext") or "").lower().lstrip(".") not in textual:
            continue
        readable += 1
        authorized = bool(entry.get("authorized")) or entry.get("authorization") == "granted" \
            or entry.get("rights_status") == "authorized"
        has_text = bool(entry.get("has_text_layer") or entry.get("text_layer"))
        if authorized and has_text:
            usable += 1
            if not usable_ref and entry.get("sha256"):
                usable_ref = hashlib.sha256(str(entry["sha256"]).encode()).hexdigest()[:12]
    out = {
        **base,
        "entries_total": len(entries),
        "readable_textual": readable,
        "authorized_with_text_layer": usable,
        "sample_ref": usable_ref,
    }
    if usable:
        out.update({
            "status": "available_but_not_auto_trialled",
            "reason": "清册中有授权+文字层样本，但要求拆解（文字抽取与条款拆分）"
                      "需既有管线/人工核对，S54 不自动读取原件；本轮仍跑合成案例，真实验证待办",
        })
    else:
        out.update({
            "reason": "清册无逐件授权标记与文字层标记并存的条目（仅有文件级可读状态），"
                      "不能证明任一原件已授权且有文字层，改跑合成案例（真实验证待办）",
        })
    return out


# ---------------------------------------------------------------------------
# 合成模块/请求基线
# ---------------------------------------------------------------------------

def _module(mid, topics, texts, requires=None, **extra):
    module = {
        "module_id": mid, "title": extra.pop("title", ""), "topics": topics,
        "requires": requires or [], "excludes": extra.pop("excludes", []),
        "parameters": extra.pop("parameters", []),
        "blocks": [{"id": bid} for bid in texts],
        "visual": {"blocks": list(texts)}, "status": "reusable",
    }
    module.update(extra)
    return module, texts


def _param(key, label):
    return {"key": key, "label": label, "type": "text", "required": True,
            "source": "drawing", "missing": "pending"}


def synth_request(**overrides) -> dict:
    """合成 composition request：参数全部回填时可完整响应（基线对照）。"""
    req = {
        "request_id": "s54-synth-001",
        "synthetic": True,
        "mode": "both",
        "tender": {
            "title": "合成实编技术标（S54）", "subtitle": "内部草稿·合成案例",
            "bid_mode": "bright", "date": "2026年12月（合成）", "page_limit": 30,
        },
        "standards_profile": dict(GOOD_PROFILE),
        "conditions": [
            "涉及屋面防水", "材料体系为卷材", "存在后续交叉作业",
            "要求成品保护", "雨季施工条件", "存在质量通病检查要求",
        ],
        "parameters": {
            "zone": "合成测试施工区域", "thickness_mm": "4",
            "material_spec": "SBS改性沥青卷材", "rainfall_threshold_mm": "25",
        },
        "chapters": [
            {"title": "季节响应与记录", "req_ids": ["REQ-RAIN"]},
            {"title": "防水与成品保护", "req_ids": ["REQ-ROOF", "REQ-PROTECT"]},
            {"title": "质量通病防治", "req_ids": ["REQ-DEFECT"]},
        ],
        "requirements": [
            {"req_id": "REQ-ROOF", "text": "屋面防水施工与节点处理，逐处检查封边质量",
             "source_page": 12, "mandatory": True, "category": "MAND",
             "criterion_id": "CR-ROOF", "topics": ["屋面防水"], "response_depth": "full"},
            {"req_id": "REQ-PROTECT", "text": "成品保护：覆盖封闭、巡查修复与移交归档",
             "source_page": 13, "mandatory": True, "topics": ["成品保护"], "response_depth": "full"},
            {"req_id": "REQ-DEFECT", "text": "质量通病防治与返修复验记录",
             "source_page": 18, "mandatory": False, "criterion_id": "CR-QUALITY",
             "topics": ["质量通病"], "response_depth": "full"},
            {"req_id": "REQ-RAIN", "text": "雨季施工响应与雨后复查恢复",
             "source_page": 21, "mandatory": True, "topics": ["雨季施工"], "response_depth": "full"},
        ],
    }
    req.update(overrides)
    return req


# ---------------------------------------------------------------------------
# 正文/图册实际内容对照
# ---------------------------------------------------------------------------

def _norm_search(text: str) -> str:
    # 还原 escape_typst_literal 的转义（\# 与 \u{24} 等），再与正文片段归一对照。
    text = re.sub(r"\\u\{([0-9a-fA-F]+)\}", lambda m: chr(int(m.group(1), 16)), str(text))
    text = re.sub(r"\\([#$@*`\[\]<>{}|\\])", r"\1", text)
    return re.sub(r"\s+", "", text.replace("​", "").replace("“", '"').replace("”", '"'))


def _typ_blob(project: Path, sub: str) -> str:
    folder = project / sub
    if not folder.is_dir():
        return ""
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*.typ")))


def cross_check_outputs(out_dir: Path | str) -> dict:
    """逐块对照 coverage 声明与正文/图册源文本实际内容，并核对页码回填。

    对每块取 coverage 中的 snippet（绑定正文首段），分别在文字型与图册型
    Typst 源文本中做归一化子串检索（先还原 Typst 转义）；已编译时另核
    PDF 页数与回填页码，页码取自实际编译结果，不以预期页序冒充。
    """
    root = Path(out_dir)
    coverage_path = root / "internal" / "coverage.json"
    if not coverage_path.is_file():
        raise TrialError("coverage_missing", "缺少 internal/coverage.json，无法对照实际内容", {})
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    modes = list(coverage.get("modes") or [])
    doc_blob = _typ_blob(root / "source" / "document", "chapters") if "both" in modes or "document" in modes else ""
    vis_blob = _typ_blob(root / "source" / "visual", "pages") if "both" in modes or "visual" in modes else ""
    if len(modes) == 1:
        single = modes[0]
        only = root / "source"
        if single == "document":
            doc_blob = _typ_blob(only, "chapters") or "\n".join(
                p.read_text(encoding="utf-8") for p in only.rglob("*.typ"))
        else:
            vis_blob = _typ_blob(only, "pages") or "\n".join(
                p.read_text(encoding="utf-8") for p in only.rglob("*.typ"))
    nd, nv = _norm_search(doc_blob), _norm_search(vis_blob)
    seen: dict[str, str] = {}
    for chapter in coverage.get("chapters") or []:
        for block in chapter.get("blocks") or []:
            qid = block.get("qualified_id") or ""
            if qid and block.get("snippet"):
                seen.setdefault(qid, str(block["snippet"]))
    for req in coverage.get("requirements") or []:
        for block in req.get("blocks") or []:
            qid = block.get("qualified_id") or ""
            if qid and block.get("snippet"):
                seen.setdefault(qid, str(block["snippet"]))
    doc_hit = vis_hit = 0
    misses: list[str] = []
    for qid, snippet in sorted(seen.items()):
        needle = _norm_search(snippet)
        if len(needle) < 8:
            continue
        in_doc = bool(nd and needle in nd)
        in_vis = bool(nv and needle in nv)
        doc_hit += int(in_doc)
        vis_hit += int(in_vis)
        if ("document" in modes and not in_doc) or ("visual" in modes and not in_vis):
            misses.append(qid)
    pages_by_req = {
        str(r.get("req_id")): {k: list(v) for k, v in (r.get("pages") or {}).items()}
        for r in coverage.get("requirements") or []
    }
    page_counts = dict((coverage.get("summary") or {}).get("page_counts") or {})
    pdf_pages: dict[str, int] = {}
    if coverage.get("page_basis") == "compiled_pdf_backfill":
        from pypdf import PdfReader
        for mode in modes:
            proj = root / "source" if len(modes) == 1 else root / "source" / mode
            pdf = proj / "main.pdf"
            if pdf.is_file():
                pdf_pages[mode] = len(PdfReader(str(pdf)).pages)
    return {
        "blocks_checked": len(seen),
        "document_hits": doc_hit,
        "visual_hits": vis_hit,
        "misses": misses,
        "modes": modes,
        "page_basis": coverage.get("page_basis"),
        "pages_by_req": pages_by_req,
        "page_counts": page_counts,
        "pdf_pages": pdf_pages,
        "complete": bool(coverage.get("complete")),
        "blocked": bool(coverage.get("blocked")),
    }


# ---------------------------------------------------------------------------
# 合成实编基线（含检查图册，同一绑定计划）
# ---------------------------------------------------------------------------

CHECK_SOURCE_DIR = "check-album"


def _check_typ_page(title: str, items: list[str], seq: int, total: int) -> str:
    esc = escape_typst_literal
    lines = [
        '#set page(width: 320mm, height: 180mm, margin: (x: 18mm, y: 14mm))',
        '#set text(font: ("SimHei", "SimSun", "Noto Sans SC", "Source Han Sans", "DejaVu Sans"), size: 12pt, lang: "zh")',
        f'#text(size: 10pt)[S54 内部草稿 · 检查图册（合成）　{seq} / {total}]',
        "",
        f"#text(size: 20pt, weight: \"bold\")[{esc(title)}]",
        "",
        "#table(columns: (10mm, 1fr, 22mm), table.header([序], [检查项（同源绑定正文）], [状态]),",
    ]
    for idx, item in enumerate(items, 1):
        lines.append(f"  [0{idx}], [{esc(item)}], [待核],")
    lines.append(")")
    return "\n".join(lines) + "\n"


def build_check_album(report: dict, out: Path, pending: list[dict] | None = None,
                      *, compile_typst: bool = False) -> dict:
    """从同一 compose 报告（bound_blocks + coverage）生成检查图册页并写私有工作区。

    复用 ``scripts/private_drafts.py`` 的展开模式：双模式只渲染一次重复块，
    检查图册按章逐要求复用同一绑定正文（``bound_blocks`` 原文），经
    ``build_check_album_pages`` 按章分块（每页至多 3 块）；全量块集合须与
    coverage 声明一致。每页 Typst 含章节标题与逐条检查项+「待核」状态，
    ``check-album.json`` 逐页登记来源块/章要求/检查项摘要/待核状态与
    编译后 PDF 页。仍只是内部草稿，不进正式交付链。
    """
    from pypdf import PdfReader  # noqa: PLC0415

    coverage = report.get("coverage") or {}
    by_req = {str(r.get("req_id")): list(r.get("blocks") or []) for r in coverage.get("requirements") or []}
    bound = report.get("bound_blocks") or {}
    chapters = []
    for chapter in report.get("chapters") or []:
        blocks = [
            {**b, "text": bound.get(str(b.get("qualified_id") or ""), "")}
            for rid in chapter.get("req_ids") or []
            for b in by_req.get(str(rid), [])
        ]
        chapters.append({**chapter, "render_blocks": blocks})
    basis = hashlib.sha256(
        json.dumps(chapters, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    pages = build_check_album_pages({"chapters": chapters, "basis_version": basis})
    album_dir = Path(out) / CHECK_SOURCE_DIR
    album_dir.mkdir(parents=True, exist_ok=True)
    typst = shutil.which("typst")
    pdf_pages: list[int] = []
    compiled = False
    if compile_typst and not typst:
        raise TrialError("typst_missing", "要求编译检查图册但未找到 typst，不伪造 PDF 页码", {})
    # Typst 工程总写出（未编译时也可仓外编译）；PDF 仅在要求编译时生成并回填页码。
    for pi, page in enumerate(pages, 1):
        _write_text(album_dir / f"{pi:02d}.typ",
                    _check_typ_page(str(page.get("title") or ""), list(page.get("items") or []), pi, len(pages)))
    main_lines: list[str] = []
    for pi in range(1, len(pages) + 1):
        if pi > 1:
            main_lines.append("#pagebreak()")
        main_lines.append(f'#include "{pi:02d}.typ"')
    _write_text(album_dir / "main.typ", "\n".join(main_lines) + "\n")
    if compile_typst and typst:
        proc = subprocess.run([typst, "compile", "main.typ"], cwd=str(album_dir),
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
        if proc.returncode != 0:
            raise TrialError("check_compile_failed",
                             f"检查图册 Typst 编译失败: {(proc.stderr or proc.stdout or '')[:500]}", {})
        compiled = True
        pdf_pages = list(range(1, len(PdfReader(str(album_dir / "main.pdf")).pages) + 1))
    # 待核参数按来源块反查（同源 pending.json 的 blocks 字段为 qualified id）
    pend_by_block: dict[str, list[str]] = {}
    for item in pending or []:
        for qid in item.get("blocks") or []:
            pend_by_block.setdefault(str(qid), []).append(str(item.get("key") or ""))
    chapter_pages: dict[str, list[int]] = {}
    page_records: list[dict] = []
    for idx, page in enumerate(pages):
        pdf_page = pdf_pages[idx] if idx < len(pdf_pages) else None
        item_qids = [str(q) for q in (page.get("block_ids") or [])]
        pending_keys = sorted({k for q in item_qids for k in pend_by_block.get(q, [])})
        record = {
            "page_id": page.get("page_id"),
            "chapter_id": page.get("chapter_id"),
            "title": page.get("title"),
            "kind": page.get("kind"),
            "source_blocks": item_qids,
            "pdf_page": pdf_page,
            "items": list(page.get("items") or []),
            "item_count": len(page.get("items") or []),
            "pending_keys": pending_keys,
            "status": "待核",
        }
        page_records.append(record)
        chapter_pages.setdefault(str(page.get("chapter_id")), []).append(pdf_page if pdf_page is not None else idx + 1)
    index_doc = {
        "format": "s54-check-album-index",
        "synthetic": True,
        "draft_only": True,
        "formal_delivery": False,
        "basis_version": basis,
        "compiled": compiled,
        "pages_total": len(pages),
        "page_records": page_records,
    }
    _write_json(album_dir / "check-album.json", index_doc)
    _write_text(album_dir / "README.md",
                "# S54 检查图册（合成内部草稿）\n\n"
                "来源：与双模式组稿同一绑定计划（bound_blocks 原文），按章/要求展开，"
                "每页至多 3 块；逐页登记见 check-album.json，不进正式交付清单。"
                "PDF 由 main.typ 编译；未编译时 pdf_page 为预期页序。\n")
    return {
        "dir_category": "私有工作区/S54检查图册（内部草稿）",
        "compiled": compiled,
        "basis_version": basis,
        "pages_total": len(pages),
        "pdf_pages": pdf_pages,
        "chapter_count": len({str(p.get("chapter_id")) for p in pages}),
        "chapter_pages": chapter_pages,
        "page_records": page_records,
        "artifacts": ["check-album/main.typ 与分章检查页 .typ（内部草稿）",
                      "check-album/check-album.json",
                      "check-album/main.pdf（已编译时）"],
    }


def run_happy_trial(base: Path, *, compile_pdf: bool = False) -> dict:
    """合成基线：双模式组稿 + 检查图册（同一计划）+ 正文/图册实际内容对照。

    ``compile_pdf=True`` 时双模式与检查图册均编译并回填实际页码；
    检查图册无 typst 时按预期页序登记并在结果中如实标注未编译，不伪造。
    """
    out = base / "happy"
    workspace = load_module_workspace(SYNTH_WORKSPACE)
    report = compose_modules(
        synth_request(), workspace["modules"], workspace["texts_by_module"], out,
        compile_pdf=compile_pdf,
    )
    pending = json.loads((out / "internal" / "pending.json").read_text(encoding="utf-8")).get("parameters") or []
    check_album = build_check_album(report, out, pending=pending, compile_typst=compile_pdf)
    check = cross_check_outputs(out)
    return {
        "ok": True,
        "compile_pdf": compile_pdf,
        "complete": report["complete"],
        "blocked": report["blocked"],
        "selected_modules": report["selected"],
        "summary": report["summary"],
        "cross_check": check,
        "check_album": check_album,
        "artifacts": ["happy/source（document+visual Typst 工程，内部草稿）",
                     "happy/internal/coverage.json", "happy/internal/pending.json",
                     "happy/internal/gaps.json", "happy/internal/conflicts.json",
                     "happy/check-album（检查图册 Typst + check-album.json，内部草稿）"],
    }


# ---------------------------------------------------------------------------
# 反例
# ---------------------------------------------------------------------------

def _case_result(name: str, code: str, reason: str, *, blocked: bool = True,
                 source_pages=None, output_pages=None, extra=None) -> dict:
    result = {
        "name": name, "blocked": blocked, "code": code, "reason": reason,
        "source_pages": list(source_pages or []),
        "output_pages": dict(output_pages or {}),
    }
    if extra:
        result.update(extra)
    return result


def case_alternative_choice() -> dict:
    """任选反例：「卷材或涂膜」任一肯定证据即响应；「卷材和涂膜」只满足一项不得冒充。"""
    module, texts = _module(
        "roof.coat", ["屋面防水", "涂膜"], {"b01": "屋面采用卷材防水施工，检查记录齐全。"}
    )

    # 用 plan_composition 做纯裁决对照（不写工程）。
    from tenderblueprint.distill.compose import plan_composition

    def plan_only(text, req_id):
        req = {
            "request_id": "s54-alt", "synthetic": True, "mode": "both",
            "tender": {"title": "合成任选反例", "bid_mode": "bright"},
            "conditions": [],
            "requirements": [{"req_id": req_id, "text": text, "mandatory": True,
                              "topics": ["屋面防水"], "source_page": 7}],
        }
        return plan_composition(req, [module], {"roof.coat": texts})

    or_plan = plan_only("屋面防水必须采用卷材或涂膜。", "R-ALT-OR")
    and_plan = plan_only("屋面防水必须采用卷材和涂膜。", "R-ALT-AND")
    or_row, and_row = or_plan["requirements"][0], and_plan["requirements"][0]
    blocked = or_row["status"] == "responded" and and_row["status"] == "mandatory_gap" \
        and not and_row["blocks"] and and_plan["blocked"]
    return _case_result(
        "alternative_choice", "conditional_unknown" if blocked else "unexpected_pass",
        "任选（或）有一项肯定证据即允许；并列（和）只满足卷材、无涂膜证据时"
        "裁决 conditional_unknown 且强制要求 mandatory_gap，不得以单项冒充全部响应",
        blocked=blocked, source_pages=[7],
        output_pages={"R-ALT-OR": {}, "R-ALT-AND": {}},
        extra={"or_status": or_row["status"], "and_status": and_row["status"],
               "and_gap_codes": sorted({g["code"] for g in and_plan["gaps"]})},
    )


def case_forbidden_practice(base: Path) -> dict:
    """禁止工法：显式指定含禁用卷材的模块，强制要求阻断且禁用句不进正文/图册。"""
    module, texts = _module(
        "roof.coil", ["屋面防水", "卷材"],
        {"b01": "屋面防水层采用SBS改性沥青卷材铺贴，搭接宽度按设计。"},
        requires=["涉及屋面防水"],
    )
    req = {
        "request_id": "s54-ban", "synthetic": True, "mode": "both",
        "tender": {"title": "合成禁止工法反例", "bid_mode": "bright"},
        "conditions": ["涉及屋面防水"],
        "requirements": [{"req_id": "R-BAN", "text": "屋面防水禁止采用卷材铺贴。",
                          "mandatory": True, "topics": ["屋面防水"],
                          "module_ids": ["roof.coil"], "source_page": 9}],
    }
    out = base / "forbidden" / "out"
    report = compose_modules(req, [module], {"roof.coil": texts}, out)
    coverage = report["coverage"]
    row = next(r for r in coverage["requirements"] if r["req_id"] == "R-BAN")
    banned = "SBS改性沥青卷材铺贴"
    doc_blob = _typ_blob(out / "source" / "document", "chapters")
    vis_blob = _typ_blob(out / "source" / "visual", "pages")
    absent = banned not in doc_blob and banned not in vis_blob
    gap_codes = sorted({g["code"] for g in report["gaps"]["gaps"]})
    blocked = row["status"] == "mandatory_gap" and row["blocks"] == [] \
        and "forbidden_practice_conflict" in gap_codes and absent \
        and coverage["blocked"] and not coverage["complete"]
    return _case_result(
        "forbidden_practice", "forbidden_practice_conflict",
        "候选模块肯定采用禁用卷材做法，裁决 forbidden；强制要求 mandatory_gap，"
        "禁用句未进入文字型正文与图册源文本，缺口登记禁止做法排除措施",
        blocked=blocked, source_pages=[9], output_pages={"R-BAN": row.get("pages") or {}},
        extra={"row_status": row["status"], "banned_sentence_in_doc": banned in doc_blob,
               "banned_sentence_in_visual": banned in vis_blob, "gap_codes": gap_codes},
    )


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _make_addendum_project(root: Path) -> tuple[Path, str]:
    """合成补遗项目：源文 4 页，基线要求为「进度计划应包含10项工作内容」（源页 1）。"""
    if (root / "project-state.json").is_file():
        shutil.rmtree(root)  # 本脚本自有合成子目录，同根重跑时重建，不碰其他目录
    init_project(root, name="S54补遗链合成项目")
    src = "src-s54"
    _write_json(root / "data" / "sources.json", [{
        "source_id": src, "path": "input/tender.txt", "type": "txt",
        "sha256": hashlib.sha256(b"s54-tender").hexdigest(), "page_count": 4,
        "status": "registered",
    }])
    pages = []
    for page, text in (
        (1, "进度计划应包含10项工作内容和资源配置。"),
        (2, "补遗更正：进度计划由10项改为6项工作内容。"),
        (3, "后续页只登记与本条无关的一般说明。"),
        (4, "末页登记完毕。"),
    ):
        rel = root / "analysis" / "text" / src / f"p{page:04d}.txt"
        rel.parent.mkdir(parents=True, exist_ok=True)
        rel.write_text(text, encoding="utf-8", newline="\n")
        pages.append({"page": page, "chars": len(text), "text_path": rel.relative_to(root).as_posix()})
    _write_json(root / "analysis" / "index.json", {"sources": [{
        "source_id": src, "path": "input/tender.txt", "type": "txt",
        "page_count": 4, "pages": pages,
    }]})
    _write_json(root / "data" / "requirements.json", [{
        "req_id": "req-plan-1", "text": "进度计划应包含10项工作内容", "category": "REQ",
        "mandatory": True, "applicability": "applicable", "status": "open",
        "source_id": src, "locator": {"page": 1, "clause": "3.1"}, "version": "1",
        "evidence_ids": [],
    }])
    return root, src


def case_addendum_tamper(base: Path) -> dict:
    """补遗 10→6 已提交后篡改为 9：伪造摘录页与分叉旧版均须阻断，叶版本仍为 6。"""
    root, src = _make_addendum_project(base / "addendum" / "project")

    def batch(entries, name):
        path = base / "addendum" / name
        _write_json(path, {"batch": "s54-add", "source_id": src, "addendums": entries})
        return path

    first_entry = {
        "source_id": src, "base_requirement_id": "req-plan-1",
        "locator": {"page": 2, "clause": "补遗1"},
        "excerpt": "进度计划由10项改为6项工作内容", "action": "replace",
        "new_text": "进度计划应包含6项工作内容",
    }
    committed = apply_addendums(root, batch([first_entry], "a1-10to6.json"), commit=True)
    leaf_id = committed["entries"][0]["new_req_id"]
    # 篡改一：伪造第 3 页摘录（源文第 3 页无此句），试图把 6 改成 9。
    tamper_entry = {
        "source_id": src, "base_requirement_id": leaf_id,
        "locator": {"page": 3, "clause": "补遗2"},
        "excerpt": "进度计划由6项改为9项工作内容", "action": "replace",
        "new_text": "进度计划应包含9项工作内容",
    }
    trial = apply_addendums(root, batch([tamper_entry], "a2-tamper9.json"))
    trial_codes = [i["code"] for i in trial["entries"][0]["issues"]]
    commit_code = ""
    try:
        apply_addendums(root, batch([tamper_entry], "a2-tamper9.json"), commit=True)
    except AddendumError as exc:
        commit_code = exc.code
    # 篡改二：从已 superseded 的 10 版分叉直接写 9（版本冲突）。
    fork_entry = dict(first_entry, new_text="进度计划应包含9项工作内容")
    fork_trial = apply_addendums(root, batch([fork_entry], "a3-fork9.json"))
    fork_codes = [i["code"] for i in fork_trial["entries"][0]["issues"]]
    fork_commit_code = ""
    try:
        apply_addendums(root, batch([fork_entry], "a3-fork9.json"), commit=True)
    except AddendumError as exc:
        fork_commit_code = exc.code
    reqs = {r["req_id"]: r for r in json.loads((root / "data" / "requirements.json").read_text(encoding="utf-8"))}
    leaf = reqs.get(leaf_id, {})
    blocked = committed["counts"]["verified"] == 1 and trial["entries"][0]["status"] == "rejected" \
        and "excerpt_not_found" in trial_codes and commit_code == "addendums_rejected" \
        and "addendum_version_conflict" in fork_codes and fork_commit_code == "addendums_rejected" \
        and leaf.get("text") == "进度计划应包含6项工作内容" and not leaf.get("superseded_by")
    return _case_result(
        "addendum_10_to_6_tamper_9", "addendums_rejected",
        "10→6 补遗（摘录页 2 字面命中）已提交为叶版本；再以伪造摘录页改 9 被 "
        "excerpt_not_found 驳回、从已替代版本分叉改 9 被 addendum_version_conflict 驳回，"
        "登记未写入，叶版本仍为 6 项",
        blocked=blocked, source_pages=[1, 2, 3],
        output_pages={"addendum_locator_page": 2, "tamper_claimed_page": 3},
        extra={"leaf_text": leaf.get("text"), "leaf_version": leaf.get("version"),
               "tamper_codes": trial_codes, "tamper_commit_code": commit_code,
               "fork_codes": fork_codes, "fork_commit_code": fork_commit_code},
    )


def case_standard_expired() -> dict:
    """标准失效：引用已废止条文时选材阶段 standards_blocked（组稿 fail-closed）。"""
    module, texts = _module("roof.ok", ["屋面防水"], {"b01": "屋面防水施工与检查记录齐全，留存记录。"})
    req = {
        "request_id": "s54-std", "synthetic": True, "mode": "document",
        "tender": {"title": "合成标准失效反例", "bid_mode": "bright"},
        "standards_profile": dict(REPEALED_PROFILE),
        "conditions": [],
        "requirements": [{"req_id": "R-STD", "text": "屋面防水施工与检查记录。",
                          "mandatory": True, "topics": ["屋面防水"], "source_page": 12}],
    }
    code, blockers = "", []
    try:
        from tenderblueprint.distill.compose import plan_composition
        plan_composition(req, [module], {"roof.ok": texts})
    except ComposeError as exc:
        code = exc.code
        details = exc.details if isinstance(exc.details, dict) else {}
        blockers = [b.get("code") for b in details.get("blockers") or []]
    blocked = code == "standards_blocked" and "repealed_clause_cited" in blockers
    return _case_result(
        "standard_repealed_clause", code or "unexpected_pass",
        "项目画像引用 GB 50300-2013 第 5.0.8 条（已废止条文），选材标准核查未通过，"
        "组稿以 standards_blocked 拒绝，不生成正文",
        blocked=blocked, source_pages=[12], output_pages={},
        extra={"blockers": blockers},
    )


def case_revoked_figure_source(base: Path) -> dict:
    """撤销图源：内容包撤销 roof.waterproof 后选材剔除该模块，强制要求成缺口。"""
    ws = base / "revoked" / "ws"
    if ws.exists():
        shutil.rmtree(ws)
    shutil.copytree(SYNTH_WORKSPACE, ws)
    library = base / "revoked" / "lib"
    if library.exists():
        shutil.rmtree(library)  # 同根重跑重建本脚本的内容包副本
    build_release(ws, library, "1.0.0", package_kind="private", created_at=PACKAGE_CREATED_AT)
    revoke_module(library, "roof.waterproof", "S54反例：图源质量失效，撤销隔离（合成）",
                  revoked_at="2026-12-13T00:00:00Z")
    req = synth_request()
    req["request_id"] = "s54-revoked"
    report = compose(req, base / "revoked" / "out",
                     source={"package": str(library), "expected_kind": "private"})
    row = next(r for r in report["coverage"]["requirements"] if r["req_id"] == "REQ-ROOF")
    gap_codes = sorted({g["code"] for g in report["gaps"]["gaps"] if g.get("req_id") == "REQ-ROOF"})
    blocked = "roof.waterproof" not in report["selected"] and row["status"] == "mandatory_gap" \
        and row["blocks"] == [] and report["blocked"]
    return _case_result(
        "revoked_figure_source", "no_matching_module",
        "内容包撤销 roof.waterproof 后可用目录不再含该模块，组稿选材未选入撤销模块，"
        "屋面防水强制要求记 mandatory_gap（no_matching_module），不以其他模块冒充图源正文",
        blocked=blocked, source_pages=[12], output_pages={"REQ-ROOF": row.get("pages") or {}},
        extra={"selected_modules": report["selected"], "row_status": row["status"],
               "req_roof_gap_codes": gap_codes,
               "revoked_module_ids": (report["coverage"].get("source") or {}).get("revoked_module_ids")},
    )


def case_digest_change(base: Path) -> dict:
    """摘要变化：篡改 coverage 标准 digest 后正式导出前核查以 standards_binding_stale 阻断。"""
    project = base / "digest" / "project"
    project.mkdir(parents=True, exist_ok=True)
    digest = check_project(stage="content", profile=dict(GOOD_PROFILE), blocks=[])["digest"]
    _write_json(project / "internal" / "coverage.json", {
        "standards": {"profile": dict(GOOD_PROFILE), "blocks": [], "passed": True, "digest": digest},
    })
    try:
        formal_check(project)
        baseline_code = ""
    except ExportError as exc:
        baseline_code = exc.code
    # 篡改摘要（伪造为全零），模拟成稿后标准依据被悄悄替换。
    _write_json(project / "internal" / "coverage.json", {
        "standards": {"profile": dict(GOOD_PROFILE), "blocks": [], "passed": True, "digest": "0" * 64},
    })
    code, blockers = "", []
    try:
        formal_check(project)
    except ExportError as exc:
        code = exc.code
        details = exc.details if isinstance(exc.details, dict) else {}
        blockers = [b.get("code") for b in details.get("blockers") or []]
    blocked = baseline_code == "" and code == "standards_blocked" \
        and "standards_binding_stale" in blockers
    return _case_result(
        "standards_digest_change", code or "unexpected_pass",
        "未篡改时 formal_check 通过；篡改 digest 后按当前标准库复算不一致，"
        "以 standards_blocked / standards_binding_stale 阻断正式导出，须重新组稿审核",
        blocked=blocked, source_pages=[], output_pages={},
        extra={"baseline_code": baseline_code, "blockers": blockers},
    )


def case_draft_formal_export(base: Path) -> dict:
    """草稿误导出：草稿工作区组稿有 draft_manifest，且正式导出闸门抛 draft_workspace。"""
    from tenderblueprint.quality.export import _validate_composition

    module, texts = _module(
        "draft.roof", ["屋面防水"],
        {"method": "屋面涂膜防水施工。", "checks": "项目核对 {{zone}}。"},
        requires=["涉及屋面防水"],
        parameters=[_param("zone", "作业区域")],
        draft_only=True, allow_auto_insert=False, review_status="pending_review",
        review={"status": "unreviewed", "draft_material_only": True},
    )
    req = {
        "request_id": "s54-draft", "synthetic": True, "mode": "both",
        "draft_workspace": True,
        "tender": {"title": "合成草稿反例", "bid_mode": "bright"},
        "conditions": ["涉及屋面防水"], "parameters": {"zone": "合成测试施工区域"},
        "requirements": [{"req_id": "R-DRAFT", "text": "屋面防水施工。",
                          "mandatory": True, "topics": ["屋面防水"], "source_page": 4}],
    }
    out = base / "draft-export" / "out"
    report = compose_modules(req, [module], {"draft.roof": texts}, out)
    marker = out / "internal" / "draft_manifest.json"
    coverage_path = out / "internal" / "coverage.json"
    code = ""
    try:
        _validate_composition(coverage_path, {}, {})
    except ExportError as exc:
        code = exc.code
    draft = report["draft"]
    blocked = marker.is_file() and code == "draft_workspace" \
        and draft.get("draft_only") is True and draft.get("formal_manifest") is False \
        and draft.get("release_ready") is False and report["layers"].get("release_ready") is False
    return _case_result(
        "draft_as_formal_export", code or "unexpected_pass",
        "未审核草稿模块只能在显式草稿工作区组稿，产物带 draft_manifest.json 且 "
        "release_ready=False；正式导出闸门 _validate_composition 抛 draft_workspace，"
        "完整 export_project 全链路另见 test_s47_export（需四件套项目）",
        blocked=blocked, source_pages=[4], output_pages={"R-DRAFT": {}},
        extra={"draft_manifest_present": marker.is_file(), "draft": draft},
    )


def case_compile_failure_recovery(base: Path) -> dict:
    """编译失败恢复：合成注入 compile_project 失败时上一版输出原样保留。"""
    workspace = load_module_workspace(SYNTH_WORKSPACE)
    out = base / "compile-recovery" / "out"
    compose_modules(synth_request(), workspace["modules"], workspace["texts_by_module"], out)
    coverage_before = (out / "internal" / "coverage.json").read_bytes()
    main_before = (out / "source" / "document" / "main.typ").read_bytes()

    def fail(_path):
        raise ComposeError("compile_failed", "S54合成编译失败注入")

    original = _compose_mod.compile_project
    _compose_mod.compile_project = fail  # type: ignore[misc]
    code = ""
    try:
        compose_modules(synth_request(mode="document"), workspace["modules"],
                        workspace["texts_by_module"], out, compile_pdf=True)
    except ComposeError as exc:
        code = exc.code
    finally:
        _compose_mod.compile_project = original  # type: ignore[misc]
    intact = (out / "internal" / "coverage.json").read_bytes() == coverage_before \
        and (out / "source" / "document" / "main.typ").read_bytes() == main_before
    blocked = code == "compile_failed" and intact
    return _case_result(
        "compile_failure_recovery", code or "unexpected_pass",
        "注入编译失败后 compose 暂存未发布，上一版 coverage/main.typ 字节不变，"
        "旧版完整保留可继续预览（不产生半套新版）",
        blocked=blocked, source_pages=[], output_pages={},
        extra={"previous_output_intact": intact},
    )


# ---------------------------------------------------------------------------
# 编排
# ---------------------------------------------------------------------------

REVERSE_CASE_NAMES = [
    "alternative_choice", "forbidden_practice", "addendum_10_to_6_tamper_9",
    "standard_repealed_clause", "revoked_figure_source", "standards_digest_change",
    "draft_as_formal_export", "compile_failure_recovery",
]

CAPABILITY_GAPS = [
    "私有清册（index.json）无逐件授权/文字层标记：真实样本实编须先补授权登记与文字层探测结论，"
    "再走既有文字抽取+要求拆解管线；本轮回退合成案例，真实验证待办",
    "完整 export_project 全链路草稿阻断未在本脚本内跑（需四件套项目+评审签认链），"
    "本脚本在正式导出闸门 _validate_composition 与 draft_manifest 标记上实测 fail-closed",
    "标准核查依赖仓内公开种子记录（seed）判定废止/摘要，真实项目须接正式标准库复核渠道",
]


def run_trial(*, work_root: Path | str | None = None, compile_pdf: bool = False,
              index_path: Path | str | None = None) -> dict:
    """跑探针+合成基线+八项反例，写脱敏报告到私有工作区并返回（报告文本不含私有路径）。"""
    root = private_workspace_root(work_root)
    root.mkdir(parents=True, exist_ok=True)
    base = root / "work"
    base.mkdir(parents=True, exist_ok=True)
    probe = probe_real_sample(index_path)
    happy = run_happy_trial(base, compile_pdf=compile_pdf)
    cases = [
        case_alternative_choice(),
        case_forbidden_practice(base),
        case_addendum_tamper(base),
        case_standard_expired(),
        case_revoked_figure_source(base),
        case_digest_change(base),
        case_draft_formal_export(base),
        case_compile_failure_recovery(base),
    ]
    report = {
        "format": "s54-trial-report",
        "synthetic": True,
        "draft_only": True,
        "formal_delivery": False,
        "sample_probe": probe,
        "mode_note": "合成案例实编（私有样本不可用时回退）；真实验证待办见 pending_manual",
        "happy": happy,
        "reverse_cases": cases,
        "all_reverse_blocked": all(c["blocked"] for c in cases),
        "pending_manual": [
            "真实授权+文字层样本选定后，人工确认要求拆解清单与评分关联再实编（本轮未读原件）",
            "真实样本的 A4 页数/纸张与图册页型须以招标版面要求为准，合成基线页数只证明管线可跑通",
            "pending 参数（真实图纸参数）须由项目事实回填，禁止沿用合成值",
        ],
        "capability_gaps": CAPABILITY_GAPS,
        "generated_categories": [
            "私有工作区/S54合成案例输出（source 双模式工程 + internal 覆盖报告，内部草稿）",
            "私有工作区/S54反例工作区（补遗/撤销包/草稿/编译恢复的合成中间产物）",
        ],
    }
    report = sanitize(report, root)
    _write_json(root / "s54-report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S54 技术标实编与导出反例（合成案例；只生成内部草稿）")
    parser.add_argument("--work-dir", default=None,
                        help="输出根（默认 %%LOCALAPPDATA%%\\TenderBlueprint\\s54；拒绝仓内路径）")
    parser.add_argument("--compile", action="store_true",
                        help="编译 Typst 双模式并回填实际页码（无 typst 时报错并在报告中如实失败，不伪造）")
    parser.add_argument("--index", default=None, help="私有清册 index.json 路径（默认私有工作区清册，只读元数据）")
    args = parser.parse_args(argv)
    report = run_trial(work_root=args.work_dir, compile_pdf=args.compile, index_path=args.index)
    happy = report["happy"]
    check = happy["cross_check"]
    print(f"S54 合成实编完成：complete={happy['complete']} blocked={happy['blocked']} "
          f"模式={','.join(check['modes'])} 页口径={check['page_basis']}")
    print(f"实际内容对照：块 {check['blocks_checked']}，正文命中 {check['document_hits']}，"
          f"图册命中 {check['visual_hits']}，未命中 {len(check['misses'])}")
    ca = happy.get("check_album") or {}
    print(f"检查图册：共 {ca.get('pages_total')} 页，已编译={ca.get('compiled')}，"
          f"章节页码={ca.get('chapter_pages')}（内部草稿）")
    print(f"样本探针：{report['sample_probe']['status']}（真实样本待办={report['sample_probe']['real_trial_pending']}）")
    for case in report["reverse_cases"]:
        print(f"反例 {case['name']}：blocked={case['blocked']} code={case['code']} "
              f"源页={case['source_pages']} 输出页={case['output_pages']}")
    print(f"全部反例按预期阻断：{report['all_reverse_blocked']}；脱敏报告在私有工作区 s54/s54-report.json（内部草稿）")
    return 0 if report["all_reverse_blocked"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
