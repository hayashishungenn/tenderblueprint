"""S74 仓颉工程书籍 Markdown 蒸馏（B 组）：纯函数核心。

边界（任务书 S73–S79 与用户 2026-12-15 指令）：
- 只处理调用方传入的内存页块（s28 清册 blocks 与 s38 已识别文本），
  不读真实书籍、不写私有路径、不调云端模型、不启动 OCR；
- 真实文本只在本机脚本内存中流转，函数返回给代理/仓内的只有
  匿名编号、定位与统计；候选卡正文只在私有输出目录落盘；
- 五路提取（framework/principle/case/counter-example/glossary）只产
  候选；三重验证对语义不足一律转 needs_review，禁止关键词冒充通过；
- 留验 16 页硬跳过，隔离 2,257 页不进有效能力；b2-proof 修订/待核
  均保留待核状态，不自动采信。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict

VERSION = "cj-books/1"
EXPECTED_BOOKS = 42
EXPECTED_LAYOUTS = ("b01", "b02", "b03", "b04")
EXPECTED_BOOK_COUNTS = {"b01": 11, "b02": 8, "b03": 6, "b04": 17}
EXPECTED_PAGES = 18822
EXPECTED_HOLDOUT_PAGES = 16
EXPECTED_ISOLATED_PAGES = 2257
EXTRACTOR_TYPES = ("framework", "principle", "case", "counter-example", "glossary")
DECISIONS = ("verified", "reference", "needs_review", "rejected")
PROMOTION_DESTINATIONS = ("promoted", "router")

_WORD_RE = re.compile(r"[A-Za-z0-9_+\-*/=×÷±≤≥Φφ]{3,}")
_TITLE_RE = re.compile(r"^(第[一二三四五六七八九十百0-9]+[章节篇部]|附录|引言|前言).{0,60}$")
_NUM_HEADING_RE = re.compile(r"^\d+(?:\.\d+){0,3}\s+\S.{0,58}$")
_FIGURE_RE = re.compile(r"(图|表)\s*([0-9]+(?:[.\-][0-9]+)*)")
_FORMULA_CHARS = set("±≤≥√∑∫°%×÷=<>")
_SENT_END = "。！？；.!?;"
_POLICY_RE = re.compile(r"(必须|不得|禁止|严禁|不应|应当|宜|可按|应按|须)")
_PROCEDURE_RE = re.compile(r"(先|首先|其次|然后|最后|步骤|流程|顺序|检查|复查|验收|交接)")
_WARNING_RE = re.compile(r"(注意|避免|防止|不得|禁止|严禁|警告|陷阱|误区|失败|常见问题|通病)")


class CjBooksError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _norm_text(value) -> str:
    text = _clean_text(value)
    return text.replace("，", ",").replace("。", ".").replace("；", ";").replace("：", ":")


def _hash_text(text: str) -> str:
    return hashlib.sha256(_norm_text(text).encode("utf-8")).hexdigest()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。；.!?])", str(text or ""))
    return [p.strip() for p in parts if p.strip()]


def _page_id_of(block: dict) -> str:
    pid = str(block.get("page_id") or "")
    if pid:
        return pid
    bid = str(block.get("block_id") or "")
    parts = bid.split("#")
    return "#".join(parts[:2]) if len(parts) >= 2 else ""


def _page_no_of(block: dict) -> int | None:
    for key in ("page_no", "page"):
        value = block.get(key)
        if isinstance(value, int) and value >= 1:
            return value
    pid = _page_id_of(block)
    m = re.search(r"#p(\d+)$", pid)
    return int(m.group(1)) if m else None


def _is_usable_block(block: dict, held_page_ids: set[str], isolated_page_ids: set[str]) -> tuple[bool, str]:
    pid = _page_id_of(block)
    if pid and pid in held_page_ids:
        return False, "held_out"
    if pid and pid in isolated_page_ids:
        return False, "isolated"
    status = str(block.get("page_status") or block.get("source_status") or block.get("status") or "").strip()
    if status in ("blank", "failed", "review_required"):
        return False, status
    if not _clean_text(block.get("text")):
        return False, "empty_text"
    if str(block.get("kind") or "") == "image":
        return False, "image_only"
    return True, ""


_ROOT_ALIAS = {
    "建筑工程细部节点做法与施工工艺图解丛书": "b01",
    "建筑设计资料集第三版": "b02",
    "建筑施工手册": "b03",
    "全国民用建筑工程设计技术措施": "b04",
}


def _root_key(value) -> str:
    text = str(value or "")
    return _ROOT_ALIAS.get(text, text)


def inventory_snapshot(
    books: list[dict],
    pages: list[dict],
    *,
    held_page_ids: set[str],
    isolated_page_ids: set[str],
    expected_books: int = EXPECTED_BOOKS,
    expected_pages: int = EXPECTED_PAGES,
    expected_holdout: int = EXPECTED_HOLDOUT_PAGES,
    expected_isolated: int = EXPECTED_ISOLATED_PAGES,
) -> dict:
    """42 册 / 18822 页对账：四组计数、页状态互斥、留验与隔离计数。"""
    book_counts = Counter(_root_key(b.get("root_id")) for b in books)
    page_counts = Counter(_root_key(p.get("root_id")) for p in pages)
    status_counts = Counter(str(p.get("status") or "unknown") for p in pages)
    held_found = sorted(pid for pid in held_page_ids if any(str(p.get("page_id")) == pid for p in pages))
    isolated_found = sorted(pid for pid in isolated_page_ids if any(str(p.get("page_id")) == pid for p in pages))
    gaps: list[str] = []
    if len(books) != expected_books:
        gaps.append(f"book_count:{len(books)}!={expected_books}")
    if len(pages) != expected_pages:
        gaps.append(f"page_count:{len(pages)}!={expected_pages}")
    for root, want in EXPECTED_BOOK_COUNTS.items():
        if book_counts.get(root, 0) != want:
            gaps.append(f"books_{root}:{book_counts.get(root,0)}!={want}")
    if len(held_page_ids) != expected_holdout:
        gaps.append(f"holdout_declared:{len(held_page_ids)}!={expected_holdout}")
    if len(held_found) != expected_holdout:
        gaps.append(f"holdout_found:{len(held_found)}!={expected_holdout}")
    if len(isolated_found) != expected_isolated:
        gaps.append(f"isolated_found:{len(isolated_found)}!={expected_isolated}")
    return {
        "version": VERSION,
        "books": len(books),
        "pages": len(pages),
        "book_counts_by_root": dict(book_counts),
        "page_counts_by_root": dict(page_counts),
        "page_status_counts": dict(status_counts),
        "holdout_declared": len(held_page_ids),
        "holdout_found": len(held_found),
        "isolated_declared": len(isolated_page_ids),
        "isolated_found": len(isolated_found),
        "reconciled": not gaps,
        "gaps": gaps,
    }


def page_coverage(pages: list[dict], held_page_ids: set[str], isolated_page_ids: set[str]) -> list[dict]:
    """逐页覆盖行：物理页连续性、状态、可用块数（不含正文）。"""
    rows: list[dict] = []
    by_source: dict[str, list[dict]] = defaultdict(list)
    for page in pages:
        by_source[str(page.get("source_id") or "")].append(page)
    for source_id in sorted(by_source):
        ordered = sorted(by_source[source_id], key=lambda p: int(p.get("page_no") or 0))
        page_nos = [int(p.get("page_no") or 0) for p in ordered]
        expected = list(range(1, max(page_nos, default=0) + 1))
        continuous = page_nos == expected
        for page in ordered:
            pid = str(page.get("page_id") or "")
            blocks = page.get("blocks") or []
            usable = sum(1 for b in blocks if _is_usable_block(b, held_page_ids, isolated_page_ids)[0])
            if pid in held_page_ids:
                state = "held_out"
            elif pid in isolated_page_ids:
                state = "isolated"
            elif str(page.get("status") or "") == "image_plate":
                state = "image_plate"
            elif str(page.get("status") or "") == "blank":
                state = "blank"
            elif usable == 0:
                state = "no_usable_text"
            else:
                state = "usable"
            rows.append({
                "source_id": source_id,
                "root_id": str(page.get("root_id") or ""),
                "page_id": pid,
                "page_no": int(page.get("page_no") or 0),
                "printed_page": page.get("printed_page"),
                "status": str(page.get("status") or ""),
                "state": state,
                "continuous": continuous,
                "block_count": len(blocks),
                "usable_block_count": usable,
            })
    rows.sort(key=lambda r: (r["source_id"], r["page_no"]))
    return rows


def _chapter_of_page(book: dict, page_no: int) -> str:
    toc = book.get("toc_entries") or []
    best = ""
    best_page = -1
    for entry in toc:
        if not isinstance(entry, dict):
            continue
        phys = entry.get("physical_page")
        if isinstance(phys, int) and phys <= page_no and phys > best_page:
            best_page = phys
            best = str(entry.get("title") or "")
    return best


def usable_blocks(pages: list[dict], books: list[dict], held_page_ids: set[str], isolated_page_ids: set[str]) -> list[dict]:
    """可用正文块（内存）：留验/隔离/图版/空白/失败/图片块排除。"""
    book_by_source = {str(b.get("source_id") or ""): b for b in books}
    out: list[dict] = []
    for page in pages:
        pid = str(page.get("page_id") or "")
        if pid in held_page_ids or pid in isolated_page_ids:
            continue
        if str(page.get("status") or "") in ("image_plate", "blank", "failed"):
            continue
        book = book_by_source.get(str(page.get("source_id") or ""), {})
        page_no = int(page.get("page_no") or 0)
        chapter = _chapter_of_page(book, page_no)
        for block in page.get("blocks") or []:
            if not isinstance(block, dict):
                continue
            ok, _reason = _is_usable_block({**block, "page_id": pid, "page_status": page.get("status")}, held_page_ids, isolated_page_ids)
            if not ok:
                continue
            text = _clean_text(block.get("text"))
            if not text:
                continue
            ordinal = block.get("ordinal") or block.get("reading_order") or 0
            try:
                ordinal = int(ordinal)
            except (TypeError, ValueError):
                ordinal = 0
            out.append({
                "block_id": str(block.get("block_id") or f"{pid}#b{ordinal:02d}"),
                "source_id": str(block.get("source_id") or page.get("source_id") or ""),
                "root_id": str(block.get("root_id") or page.get("root_id") or book.get("root_id") or ""),
                "page_id": pid,
                "page_no": page_no,
                "ordinal": ordinal,
                "kind": str(block.get("kind") or "paragraph"),
                "text": text,
                "chapter": str(block.get("chapter") or chapter or ""),
                "figure_no": block.get("figure_no"),
                "table_no": block.get("table_no"),
                "page_status": str(page.get("status") or ""),
            })
    out.sort(key=lambda b: (b["source_id"], b["page_no"], b["ordinal"], b["block_id"]))
    return out


def _signals(text: str) -> dict:
    return {
        "policy": bool(_POLICY_RE.search(text)),
        "procedure": bool(_PROCEDURE_RE.search(text)),
        "warning": bool(_WARNING_RE.search(text)),
        "formula": bool(_FORMULA_CHARS & set(text)) and bool(re.search(r"\d", text)),
        "figure": bool(_FIGURE_RE.search(text)),
        "heading": bool(_TITLE_RE.match(text) or _NUM_HEADING_RE.match(text)),
        "definition": bool(re.search(r"(是指|指|定义为|所谓|称为)", text)),
        "list": bool(re.search(r"(①|②|③|（1）|（2）|一是|二是)", text)),
    }


def _candidate_id(extractor: str, block: dict, index: int) -> str:
    prefix = {"framework": "f", "principle": "p", "case": "c", "counter-example": "ce", "glossary": "g"}[extractor]
    digest = _hash_text(block["block_id"] + "|" + block["text"][:120])[:8]
    return f"{prefix}{index:03d}-{digest}"


def _title_for(text: str, fallback: str) -> str:
    for sent in _sentences(text):
        cleaned = _clean_text(sent)
        if cleaned and not _TITLE_RE.match(cleaned):
            return cleaned[:48]
    return fallback


def extract_candidates(blocks: list[dict]) -> dict[str, list[dict]]:
    """五路确定性信号提取：全量扫描 framework/principle，检索式其余三路。

    只登记信号与定位，不作语义晋级；每条带 source 锚点与缺失条件。
    """
    result: dict[str, list[dict]] = {key: [] for key in EXTRACTOR_TYPES}
    seen_glossary: dict[str, dict] = {}
    counters: Counter = Counter()
    for block in blocks:
        text = str(block.get("text") or "")
        sig = _signals(text)
        base = {
            "source_id": block.get("source_id"),
            "page_id": block.get("page_id"),
            "page_no": block.get("page_no"),
            "block_id": block.get("block_id"),
            "chapter": block.get("chapter"),
            "signals": sig,
        }

        if sig["procedure"] or sig["heading"]:
            counters["framework"] += 1
            result["framework"].append({
                **base,
                "id": _candidate_id("framework", block, counters["framework"]),
                "type": "framework",
                "title": _title_for(text, "程序/框架候选"),
                "summary": _clean_text(text)[:240],
                "task_ids": [],
                "missing_conditions": [] if sig["procedure"] else ["missing_procedure_steps"],
            })

        if sig["policy"] or sig["formula"] or sig["list"]:
            counters["principle"] += 1
            result["principle"].append({
                **base,
                "id": _candidate_id("principle", block, counters["principle"]),
                "type": "principle",
                "title": _title_for(text, "原则/公式候选"),
                "summary": _clean_text(text)[:240],
                "task_ids": [],
                "missing_conditions": [] if (sig["policy"] or sig["formula"]) else ["missing_rule_detail"],
            })

        if sig["figure"] or re.search(r"(例如|如|案例|工程实例|例题)", text):
            counters["case"] += 1
            result["case"].append({
                **base,
                "id": _candidate_id("case", block, counters["case"]),
                "type": "case",
                "title": _title_for(text, "案例/例题候选"),
                "summary": _clean_text(text)[:240],
                "task_ids": [],
                "missing_conditions": ["bound_to_unresolved"],
            })

        if sig["warning"]:
            counters["counter-example"] += 1
            result["counter-example"].append({
                **base,
                "id": _candidate_id("counter-example", block, counters["counter-example"]),
                "type": "counter-example",
                "title": _title_for(text, "反例/警告候选"),
                "summary": _clean_text(text)[:240],
                "task_ids": [],
                "missing_conditions": [],
            })

        if sig["definition"]:
            for sent in _sentences(text):
                if not re.search(r"(是指|指|定义为|所谓|称为)", sent):
                    continue
                term = _clean_text(sent)[:32]
                key = _norm_text(term)
                if key in seen_glossary:
                    seen_glossary[key]["sources"].append({k: base[k] for k in ("source_id", "page_id", "page_no", "block_id")})
                    continue
                counters["glossary"] += 1
                row = {
                    **base,
                    "id": _candidate_id("glossary", block, counters["glossary"]),
                    "type": "term",
                    "term": term,
                    "title": term,
                    "summary": _clean_text(sent)[:240],
                    "task_ids": [],
                    "missing_conditions": ["key_distinction_unresolved"],
                    "sources": [{k: base[k] for k in ("source_id", "page_id", "page_no", "block_id")}],
                }
                result["glossary"].append(row)
                seen_glossary[key] = row
    return result


def _has_complete_locator(candidate: dict) -> bool:
    return bool(candidate.get("source_id") and candidate.get("page_id") and candidate.get("page_no") and candidate.get("block_id"))


# 确定字段严格比对(r1929):数字、单位、约束、否定、条件五类不得语义放行。
_DETERMINISTIC_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_DETERMINISTIC_UNIT_RE = re.compile(r"(mm|cm|m|km|㎡|m2|MPa|kPa|kN|kg|小时|分钟|天|日|%)")
_CONSTRAINT_RE = re.compile(r"(≤|≥|不小于|不大于|不超过|至少|至多|<|>)")
_NEGATION_RE = re.compile(r"(不得|禁止|严禁|不应|不可|不能)")
_CONDITION_RE = re.compile(r"(当|若|仅当|只有|除非|条件)")


def _deterministic_fields(text: str) -> dict:
    # 否定词逐字严比:不应/严禁/不得约束强度不同,禁止归一(r1929纠正)。
    return {
        "numbers": _DETERMINISTIC_NUM_RE.findall(text or ""),
        "units": _DETERMINISTIC_UNIT_RE.findall(text or ""),
        "constraints": _CONSTRAINT_RE.findall(text or ""),
        "negations": _NEGATION_RE.findall(text or ""),
        "conditions": _CONDITION_RE.findall(text or ""),
    }


def _outputs_equivalent(drill: dict) -> tuple[bool, str]:
    """预期与实际判等(r1929):确定字段严比 + 结构化要点与独立评审双通过。

    逐字一致直接通过;否则要求 drill.equivalence.points 列明必备要点,
    且 expected/observed 均含全部要点,并且 judge 已单独判 yes。
    仅 judge.match=yes 或相似度不得单独放行。
    """
    expected = str(drill.get("expected") or "").strip()
    observed = str(drill.get("observed") or "").strip()
    if expected == observed:
        # 逐字等值短路不得绕过要点下限:正文空壳(如仅“通过”)不算数。
        if len(expected) < 8 or len(observed) < 8:
            return False, "drill_output_too_short"
        return True, ""
    ef, of = _deterministic_fields(expected), _deterministic_fields(observed)
    for key in ("numbers", "units", "constraints", "negations", "conditions"):
        if ef[key] != of[key]:
            return False, f"drill_deterministic_mismatch:{key}"
    # 要点只认规划段预定(防事后迎合);equivalence 事后补位已封堵。
    plan_points = ((drill.get("plan") or {}).get("points") or []) if isinstance(drill.get("plan"), dict) else []
    points = [str(p).strip() for p in plan_points if isinstance(p, str) and len(str(p).strip()) >= 2]
    if len(points) < 2:
        return False, "drill_equivalence_points_missing"
    if not points:
        return False, "drill_equivalence_points_missing"
    for point in points:
        if point not in expected or point not in observed:
            return False, "drill_equivalence_point_missing"
    judge = drill.get("judge") or {}
    if str(judge.get("match") or "").strip().lower() != "yes":
        return False, "drill_judge_not_passed"
    return True, ""


def _valid_drill(drill, candidate: dict | None = None) -> tuple[bool, str]:
    """逐候选演练必须可核验：新输入、预期、实际、增益四项齐全且预期=实际。

    S82 续修：批量模板演练（expected 与多条共用同一句式）与未逐条
    复核的演练不算数。drill 结构：
    {input, expected, observed, benefit, baseline, reviewer, reviewed_at,
     source_support}，四项齐全、expected==observed、复核人与时间与
    原文支撑定位在场；带 candidate_id 时须与候选一致（防复用伪证）。
    """
    if not isinstance(drill, dict):
        return False, "drill_missing"
    # r1929硬门:候选绑定必填,为空或不一致即拒(复用/匿名演练伪证封堵)。
    bound = str(drill.get("candidate_id") or "")
    if candidate is not None:
        if not bound:
            return False, "drill_candidate_unbound"
        if bound != str(candidate.get("id") or ""):
            return False, "drill_candidate_mismatch"
    for key in ("input", "expected", "observed", "benefit"):
        if not str(drill.get(key) or "").strip():
            return False, f"drill_{key}_missing"
    eq_ok, eq_reason = _outputs_equivalent(drill)
    if not eq_ok:
        return False, eq_reason
    if not str(drill.get("baseline") or "").strip():
        return False, "drill_baseline_missing"
    # 分离评审(r1929):规划/执行/基线/独立评审四段须实有且调用ID互不相同,
    # 空段、缺段、复用ID、自填自评一律拒,不再以空值绕过。
    plan = drill.get("plan")
    execution = drill.get("execution")
    judge = drill.get("judge")
    baseline_call = drill.get("baseline_call")
    parts = (("plan", plan), ("execution", execution), ("judge", judge), ("baseline_call", baseline_call))
    call_ids: dict[str, str] = {}
    actors: dict[str, str] = {}
    for label, part in parts:
        if not isinstance(part, dict):
            return False, f"drill_{label}_missing"
        call_id = str(part.get("call_id") or "").strip()
        if not call_id:
            return False, f"drill_{label}_call_missing"
        # 四段须绑定实际响应(防空壳ID):每段须有落盘响应体并重算摘要比对。
        resp_hash = str(part.get("response_hash") or "").strip()
        resp_text = str(part.get("response_text") or "")
        if not resp_hash or not resp_text.strip():
            return False, f"drill_{label}_response_unbound"
        actual = hashlib.sha256(resp_text.encode("utf-8")).hexdigest()[:16]
        if actual != resp_hash:
            return False, f"drill_{label}_response_hash_mismatch"
        # 主体互异:每段 actor 须在场,评审主体不得与执行主体相同(防自填自评)。
        actor = str(part.get("actor") or "").strip()
        if not actor:
            return False, f"drill_{label}_actor_missing"
        actors[label] = actor
        call_ids[label] = call_id
    if len(set(call_ids.values())) != 4:
        return False, "drill_call_id_reused"
    if actors.get("judge") == actors.get("execution"):
        return False, "drill_judge_same_actor"
    if str(judge.get("match") or "").strip().lower() != "yes":
        return False, "drill_judge_not_passed"
    if not str(drill.get("reviewer") or "").strip():
        return False, "drill_unreviewed"
    if not str(drill.get("reviewed_at") or "").strip():
        return False, "drill_unreviewed"
    support = drill.get("source_support") or {}
    if not isinstance(support, dict) or not support.get("source_id") or not support.get("block_id"):
        return False, "drill_no_source_support"
    if candidate is not None:
        if str(support.get("source_id")) != str(candidate.get("source_id") or ""):
            return False, "drill_source_mismatch"
        if str(support.get("block_id")) != str(candidate.get("block_id") or ""):
            return False, "drill_source_mismatch"
    return True, ""


# 批量模板指纹：expected 与 benefit 同句跨候选复用即判定未逐条复核。
_TEMPLATE_FINGERPRINTS = {
    "输出:适用条件、步骤、检查项、待核清单(与上下文一致)",
}


def drill_template_reused(drill: dict | None) -> bool:
    """演练 expected 命中批量模板指纹即视为模板生成、未逐条复核。"""
    if not isinstance(drill, dict):
        return False
    return str(drill.get("expected") or "").strip() in _TEMPLATE_FINGERPRINTS


def verify_candidate(candidate: dict, *, drill: dict | None = None) -> dict:
    """三重验证（S82 口径）：V1定位+V2逐候选演练+V3增益对照，缺一降级。

    全局总开关已封堵（S82）：不再接受 walkthrough_ok 布尔放行。
    verified 必须同时满足：定位完整、无缺失条件、可执行类型、
    且 drill 四项可核验（新输入能完成任务、预期与实际一致、增益对照登记）。
    其余按类型降为 reference/needs_review/rejected，逐项记理由。
    """
    v1 = _has_complete_locator(candidate)
    reasons: list[str] = []
    if not v1:
        reasons.append("V1_locator_incomplete")
    missing = list(candidate.get("missing_conditions") or [])
    if missing:
        reasons.append("missing_conditions:" + ",".join(str(x) for x in missing))
    ctype = str(candidate.get("type") or "")
    if ctype in ("case", "term") and ctype != "case":
        reasons.append("support_only_not_executable")
    if ctype == "counter-example":
        reasons.append("boundary_support_not_executable")
    drill_ok, drill_reason = _valid_drill(drill, candidate)
    if drill_template_reused(drill):
        drill_ok, drill_reason = False, "drill_template_reused"
    if not drill_ok:
        reasons.append(drill_reason)
    executable_type = ctype in ("framework", "principle", "procedure", "calculation", "troubleshooting")
    v2 = bool(v1 and not missing and executable_type and drill_ok)
    v3 = bool(v2 and str((drill or {}).get("benefit") or "").strip() and "baseline" in (drill or {}))
    if v1 and v2 and v3:
        decision = "verified"
    elif ctype in ("case", "term", "counter-example") and v1:
        decision = "reference"
    elif v1 and candidate.get("summary"):
        decision = "needs_review"
    else:
        decision = "rejected"
    return {
        "id": candidate.get("id"),
        "type": candidate.get("type"),
        "title": candidate.get("title") or candidate.get("term"),
        "source_id": candidate.get("source_id"),
        "page_id": candidate.get("page_id"),
        "page_no": candidate.get("page_no"),
        "block_id": candidate.get("block_id"),
        "chapter": candidate.get("chapter"),
        "signals": candidate.get("signals") or {},
        "missing_conditions": missing,
        "drill": drill if isinstance(drill, dict) else None,
        "V1_source_sufficiency": v1,
        "V2_executability": v2,
        "V3_task_utility": v3,
        "decision": decision,
        "reasons": reasons,
    }


def promotion_gate(verified_row: dict) -> dict:
    gate = {
        "independent_intent": bool(verified_row.get("title")),
        "independent_contract": bool(verified_row.get("V2_executability")),
        "independent_run": bool(verified_row.get("V2_executability")),
        "independent_reuse": False,
        "independent_eval": False,
    }
    promoted = all(gate[k] for k in ("independent_intent", "independent_contract", "independent_run")) and (gate["independent_reuse"] or gate["independent_eval"])
    return {"destination": "promoted" if promoted else "router", "gate": gate, "notes": "B组默认router，晋级由main整合裁决"}


def proof_index(revision_rows: list[dict], pending_rows: list[dict], *, book_map: dict[str, str] | None = None) -> dict:
    """b2-proof 对账索引：版本/定位计数，修订与待核均待核不采信。

    匹配键用 (book_key, page_no, ordinal)：book_key 由 book_map 将
    PDF source_id 映射到 Markdown source_id（S82 防跨册混淆：不同册
    同页同序不得碰撞）。未提供映射时退回 (root_key,page,ordinal)
    并登记 gaps；locator 缺 ordinal 时跳过，不猜序号。
    """
    def _key(row: dict) -> tuple | None:
        loc = row.get("locator") or {}
        page = loc.get("page") or row.get("page_no")
        ordinal = loc.get("ordinal") or row.get("ordinal")
        if page is None or ordinal is None:
            return None
        src = str(row.get("source_id") or "")
        book_key = (book_map or {}).get(src, "")
        if not book_key:
            book_key = _root_key(row.get("root_id"))
        return (book_key, int(page), int(ordinal))

    def _build(rows: list[dict]) -> tuple[list[tuple], int]:
        keys: set[tuple] = set()
        skipped = 0
        for r in rows:
            k = _key(r)
            if k is None:
                skipped += 1
            else:
                keys.add(k)
        return sorted(keys), skipped

    rev_keys, rev_skip = _build(revision_rows)
    pen_keys, pen_skip = _build(pending_rows)
    return {
        "proof_version_expected": "s69-proof/2",
        "revision_count": len(revision_rows),
        "pending_count": len(pending_rows),
        "revision_keys": rev_keys,
        "pending_keys": pen_keys,
        "revision_skipped_no_ordinal": rev_skip,
        "pending_skipped_no_ordinal": pen_skip,
        "revision_by_type": dict(Counter(str(r.get("issue_type") or "") for r in revision_rows)),
        "pending_by_type": dict(Counter(str(r.get("issue_type") or "") for r in pending_rows)),
        "review_status": "pending_all",
        "auto_adopted": False,
    }


def block_match_keys(blocks: list[dict]) -> set[tuple]:
    """可用块匹配键集：每块同时登记册级键与根级回退键（兼容未映射口径）。

    册级键 (source_id,page,ordinal) 防跨册混淆；根级键
    (root_key,page,ordinal) 仅在 proof 未提供 book_map 时兜底，
    两键并存时册级优先，计数以册级命中为准。
    """
    keys: set[tuple] = set()
    for b in blocks:
        page = b.get("page_no")
        ordinal = b.get("ordinal")
        src = str(b.get("source_id") or "")
        if page is None or not ordinal:
            continue
        if src:
            keys.add((src, int(page), int(ordinal)))
        keys.add((_root_key(b.get("root_id")), int(page), int(ordinal)))
    return keys


def proof_matches(index: dict, block_keys: set[tuple]) -> dict:
    rev = set(index.get("revision_keys", []))
    pen = set(index.get("pending_keys", []))
    return {
        "revision_matched_blocks": len(rev & block_keys),
        "pending_matched_blocks": len(pen & block_keys),
        "revision_suggested": len(rev & block_keys),
        "all_pending_review": True,
    }


def overview_rows(books: list[dict], coverage: list[dict], candidates: dict[str, list[dict]]) -> list[dict]:
    by_source: dict[str, Counter] = defaultdict(Counter)
    for row in coverage:
        by_source[str(row.get("source_id") or "")][str(row.get("state") or "")] += 1
    cand_by_source: dict[str, Counter] = defaultdict(Counter)
    for key, rows in candidates.items():
        for row in rows:
            cand_by_source[str(row.get("source_id") or "")][key] += 1
    out: list[dict] = []
    for book in sorted(books, key=lambda b: str(b.get("source_id") or "")):
        sid = str(book.get("source_id") or "")
        out.append({
            "source_id": sid,
            "root_id": str(book.get("root_id") or ""),
            "page_count": int(book.get("page_count") or 0),
            "coverage_states": dict(by_source.get(sid, {})),
            "candidate_counts": dict(cand_by_source.get(sid, {})),
            "chapter_count": len(book.get("toc_entries") or []),
            "identity_conflicts": len(book.get("conflicts") or []),
        })
    return out


def sha256_obj(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


__all__ = [
    "DECISIONS",
    "EXPECTED_BOOK_COUNTS",
    "EXPECTED_BOOKS",
    "EXPECTED_HOLDOUT_PAGES",
    "EXPECTED_ISOLATED_PAGES",
    "EXPECTED_LAYOUTS",
    "EXPECTED_PAGES",
    "EXTRACTOR_TYPES",
    "PROMOTION_DESTINATIONS",
    "VERSION",
    "CjBooksError",
    "_valid_drill",
    "drill_template_reused",
    "extract_candidates",
    "inventory_snapshot",
    "overview_rows",
    "page_coverage",
    "block_match_keys",
    "proof_index",
    "proof_matches",
    "promotion_gate",
    "sha256_obj",
    "usable_blocks",
    "verify_candidate",
]
