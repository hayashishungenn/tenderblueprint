"""历史施组增量补提（S66–S67）：施组识别、专题提炼与批次发布校验。

本模块只消费已登记来源与已提取结构块（见 ``distill.extract.extract_structure``），
不读真实路径配置、不写私有根、不启动 OCR；真实本机批处理由
``scripts/history_batch.py`` 单写入者低负载执行。所有产物只含匿名
``source_id`` 与页/段定位，不含源文件绝对路径、真实文件名或正文外泄字段；
扫描页只登记交 B 组的请求，不在本模块识别。

A 组互斥处理状态（每件输入恰一个最终状态，重复件保留各自出处）：
- ``extracted`` 已提取并完成专题提炼；
- ``scanned_pending_b`` 扫描页/无文本层，单列交 B 组统一排队；
- ``needs_conversion`` 旧 DOC/PPT/XLS 等需转换后重提；
- ``unparseable`` 损坏/加密/空文件，保留原因；
- ``not_construction`` 非施组（招标/图纸/清单等），只登记不提炼。
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .modules import normalize_text, scan_residuals, text_hash

HISTORY_CONTRACT_VERSION = "history-contract/1"

PROCESS_STATUSES: tuple[str, ...] = (
    "extracted",
    "scanned_pending_b",
    "needs_conversion",
    "unparseable",
    "not_construction",
)

# 九个专题域（任务书 A 组）：总体部署、施工顺序、分部分项、进度资源、
# 场布、质量安全、交接验收、异常处置 + 工程概况（施组识别与参数隔离用）。
TOPIC_DOMAINS: tuple[str, ...] = (
    "overview",          # 工程概况
    "deployment",        # 总体部署
    "sequence",          # 施工顺序
    "subitems",          # 分部分项
    "schedule_resources",  # 进度资源
    "site_layout",       # 场布
    "quality_safety",    # 质量安全
    "handover_acceptance",  # 交接验收
    "exception_handling",   # 异常处置
)

# 专题关键词（标题/段首匹配用，仅作结构线索，语义由章节标题佐证）。
TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "overview": ("工程概况", "工程简况", "编制依据", "编制说明"),
    "deployment": ("施工部署", "总体部署", "组织管理", "项目组织", "施工组织机构"),
    "sequence": ("施工顺序", "施工流程", "工序流程", "穿插顺序"),
    "subitems": ("分部分项", "主要施工方法", "施工工艺", "分项工程"),
    "schedule_resources": ("进度计划", "工期", "劳动力", "资源计划", "材料计划", "机械设备"),
    "site_layout": ("平面布置", "施工平面", "临时设施", "现场布置"),
    "quality_safety": ("质量保证", "质量管理", "安全生产", "安全措施", "文明施工"),
    "handover_acceptance": ("验收", "交接", "移交", "竣工"),
    "exception_handling": ("异常处置", "应急", "风险防控", "不利条件", "雨期施工", "冬期施工"),
}

# 施工组织设计识别：标题含「施工组织设计/施工安排/专项施工方案」等，
# 或章节覆盖命中 ≥4 个专题域。文件名含施组仅作抽查线索，不单独认定。
CONSTRUCTION_TITLE_MARKERS: tuple[str, ...] = (
    "施工组织设计", "施工组织", "专项施工方案", "施工方案", "施工部署",
)
# 非施组明确类别：命中优先判 not_construction（招标/补遗/图纸/清单/证书等）。
NON_CONSTRUCTION_MARKERS: tuple[str, ...] = (
    "招标文件", "招标公告", "补遗", "答疑", "图纸", "工程量清单", "清单报价",
    "资格预审", "投标报价", "开标记录",
)

# 项目变量参数化：工程名称、工期、人员、尺寸、面积、日期等旧值单列参数，
# 旧承诺不得直接套用；阈值类规范值（如构造尺寸）保留在卡参数并标待核。
PARAMETER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("duration_days", re.compile(r"(\d+(?:\.\d+)?)\s*(?:天|日)")),
    ("area_sqm", re.compile(r"(\d+(?:\.\d+)?)\s*(?:㎡|m2|平方米)")),
    ("length_mm", re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm|毫米)")),
    ("person_count", re.compile(r"(\d+)\s*(?:人)")),
    ("date_iso", re.compile(r"((?:19|20)\d{2}[-/年](?:0?[1-9]|1[0-2])[-/月](?:0?[1-9]|[12]\d|3[01])日?)")),
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _relpath_safe(rel_path: str) -> str:
    """公开交换边界只用匿名定位：私有相对路径不得原样写入 sources.jsonl。

    本函数仅供脱敏统计：返回相对路径分量数与扩展名，不返回真实名。
    """
    parts = [p for p in str(rel_path or "").replace("\\", "/").split("/") if p]
    ext = Path(parts[-1]).suffix.lower().lstrip(".") if parts else ""
    return f"depth={len(parts)} ext={ext or '(none)'}"


def classify_source(*, ext: str, probe_status: str = "", name_blocked_markers: tuple[str, ...] = ()) -> dict:
    """按扩展名与结构探针状态定最终处理状态（未提炼前）。

    - ``doc/ppt/xls`` 等旧格式 → ``needs_conversion``；
    - ``pdf/docx`` 探针异常（损坏/加密/空）→ ``unparseable``；
    - 图片/无文本扫描件 → ``scanned_pending_b``（交 B 组，不启动第二 OCR）；
    - 其余未判定 → 需内容识别（调用方再结合章节覆盖定 extracted/not_construction）。
    返回 ``{status, reason, needs_b}``，status 为 None 表示须内容判定。
    """
    e = (ext or "").lower().lstrip(".")
    p = (probe_status or "").lower()
    if e in ("doc", "ppt", "xls", "pps"):
        return {"status": "needs_conversion", "reason": "旧 Office 格式需转换后重新登记，本批不执行转换", "needs_b": False}
    if p in ("corrupt", "encrypted", "empty", "permission_error"):
        return {"status": "unparseable", "reason": f"结构探针判定不可读: {p}", "needs_b": False}
    if e in ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp", "gif"):
        return {"status": "scanned_pending_b", "reason": "图片无文本层，单列交 B 组统一排队，A 不启动第二个 OCR", "needs_b": True}
    if name_blocked_markers:
        return {"status": "not_construction", "reason": f"命中非施组类别标记: {'/'.join(name_blocked_markers[:3])}", "needs_b": False}
    return {"status": None, "reason": "须结合章节目次与覆盖结果判定", "needs_b": False}


_HEADING_LIKE_RE = re.compile(
    r"^(第[一二三四五六七八九十百千\d]+[章节篇部分])\b|^([一二三四五六七八九十]+[、.．])|"
    r"^(\d+(?:\.\d+){0,3}[、.．\s])"
)


def _is_heading_like(block: dict) -> bool:
    text = (block.get("text") or "").strip()
    if not text:
        return False
    if block.get("kind") == "heading":
        return True
    # PDF 提取无标题样式：短行 + 章节编号式开头 或 含专题标题词且长度适中
    if len(text) > 60:
        return False
    if _HEADING_LIKE_RE.match(text):
        return True
    return any(k in text for k in ("施工组织设计", "工程概况", "施工部署", "进度计划")) and len(text) <= 40


def build_toc(blocks: list[dict]) -> list[dict]:
    """由标题块构建章节目次（只记标题文本与定位，不带正文）。

    PDF 文本层无标题样式时，回退到「章节编号式短行 / 含专题标题词短行」
    的保守识别；PASTE 导出件（docx 样式标题）仍以 heading 块为准。
    """
    toc: list[dict] = []
    for b in blocks:
        if "toc" in (b.get("flags") or []):
            continue
        if not _is_heading_like(b):
            continue
        text = (b.get("text") or "").strip()
        if not text:
            continue
        toc.append({
            "level": b.get("heading_level", 1),
            "title": text[:120],
            "locator": dict(b.get("locator") or {}),
            "block_id": b.get("block_id", ""),
            "inferred": b.get("kind") != "heading",
        })
    return toc


def topic_coverage(toc: list[dict], blocks: list[dict]) -> dict:
    """章节目次与九专题覆盖：标题命中为主，段首关键词为辅（线索非认定）。"""
    coverage: dict[str, dict] = {d: {"hits": 0, "titles": []} for d in TOPIC_DOMAINS}
    for entry in toc:
        title = entry["title"]
        for domain, keywords in TOPIC_KEYWORDS.items():
            if any(k in title for k in keywords):
                coverage[domain]["hits"] += 1
                if title not in coverage[domain]["titles"]:
                    coverage[domain]["titles"].append(title)
    # 辅线索：正文段落含专题关键词（仅计数，不作证据定位）
    para_texts = [normalize_text(b.get("text") or "") for b in blocks if b.get("kind") in ("paragraph", "list_item")]
    for domain, keywords in TOPIC_KEYWORDS.items():
        if coverage[domain]["hits"] == 0:
            found = sum(1 for t in para_texts if any(k in t for k in keywords))
            coverage[domain]["paragraph_hits"] = found
        else:
            coverage[domain]["paragraph_hits"] = sum(1 for t in para_texts if any(k in t for k in keywords))
    covered = sorted(d for d, c in coverage.items() if c["hits"] > 0)
    return {"domains": coverage, "covered": covered, "covered_count": len(covered)}


def is_construction_plan(toc: list[dict], coverage: dict) -> tuple[bool, str]:
    """施组识别：标题含施组标记，或九专题覆盖 ≥4 域。文件名含施组不单独认定。"""
    titles = " ".join(e["title"] for e in toc)
    for marker in CONSTRUCTION_TITLE_MARKERS:
        if marker in titles:
            # 专项施工方案与施工组织设计同等认定（任务书：专项方案及配套图表）
            return True, f"章节标题命中「{marker}」"
    if coverage.get("covered_count", 0) >= 4:
        return True, f"九专题覆盖 {coverage['covered_count']} 域（≥4）"
    return False, "无施组标题标记且专题覆盖不足 4 域"


def is_construction_plan_from_body(blocks: list[dict], coverage: dict) -> tuple[bool, str]:
    """正文兜底：无标题样式 PDF 的前 30 段含「施工组织设计」且专题覆盖 ≥2 域。

    仅作 PDF 文本层回退：标题全为推断型时用正文首部明示判定，
    避免把普通说明书误判为施组（须同时满足覆盖门槛）。
    """
    head = " ".join((b.get("text") or "")[:200] for b in blocks[:30])
    if "施工组织设计" in head and coverage.get("covered_count", 0) >= 2:
        return True, "正文首部明示「施工组织设计」且专题覆盖 ≥2 域（PDF 无样式兜底）"
    return False, ""


def extract_parameters(texts: list[str]) -> list[dict]:
    """从正文提取项目变量候选（工期/面积/尺寸/人数/日期），逐项标待核。

    旧承诺不得直接套用：每项 ``verified=False``、``source_kind=history_candidate``，
    须新项目输入绑定后方可使用；文本为空返回空列表并注明原因由调用方记缺口。
    """
    params: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for text in texts:
        if not text:
            continue
        for key, pat in PARAMETER_PATTERNS:
            for m in pat.finditer(text):
                raw = m.group(0).strip()
                norm = (key, normalize_text(raw))
                if norm in seen:
                    continue
                seen.add(norm)
                params.append({
                    "key": key,
                    "raw": raw[:60],
                    "value": m.group(1),
                    "unit": key.split("_")[-1] if "_" in key else "",
                    "verified": False,
                    "pending_reason": "历史项目变量，仅作候选参数；新项目须以招标/清单/图纸重新绑定，旧值不得直接套用",
                    "source_kind": "history_candidate",
                })
    return params[:60]  # 上限防膨胀；截断数由调用方记录


def _locator_of(block: dict) -> dict:
    loc = dict(block.get("locator") or {})
    # 只保留页/段/幻灯片等定位键，去 bbox 等几何噪声以便回查
    keep = {k: v for k, v in loc.items() if k in ("page", "printed_page", "paragraph", "slide", "cell", "row", "col", "table")}
    return keep


def build_cards_for_source(source: dict, blocks: list[dict], *, root_id: str = "three-root-a") -> dict:
    """为单份已识别施组生成专题卡草稿（deterministic 规则提炼，无外部模型）。

    每卡证据为含 root_id/source_id/sha256/locator 的非空数组；参数逐项
    记录量值、单位、条件与待核状态；项目变量单列，旧承诺不进步骤正文。
    返回 ``{cards, coverage, toc, parameters, gaps}``；无可提炼内容返回空卡 + 缺口说明。
    """
    toc = build_toc(blocks)
    coverage = topic_coverage(toc, blocks)
    ok, reason = is_construction_plan(toc, coverage)
    if not ok:
        ok2, reason2 = is_construction_plan_from_body(blocks, coverage)
        if ok2:
            ok, reason = True, reason2
    gaps: list[str] = []
    if not ok:
        gaps.append(f"未识别为施组: {reason}")
        return {"cards": [], "coverage": coverage, "toc": toc, "parameters": [], "gaps": gaps, "identified": False}

    # 标题块按专题分组（每卡至少一条标题证据）
    cards: list[dict] = []
    para_by_block = {b.get("block_id", ""): b for b in blocks}
    # 段落文本（参数化候选来源）
    all_para_texts = [(b.get("text") or "") for b in blocks if b.get("kind") in ("paragraph", "list_item", "heading")]
    params_all = extract_parameters(all_para_texts)
    if len(params_all) >= 60:
        gaps.append("参数候选达上限 60，超出部分未登记（截断）")

    # 同一 block_id 只取首次出现，防重复标题（PDF 双行同题）刷爆证据
    seen_blocks: set[str] = set()

    for domain in TOPIC_DOMAINS:
        cov = coverage["domains"].get(domain) or {}
        titles = cov.get("titles") or []
        if cov.get("hits", 0) == 0:
            # 无标题证据的专题不臆造卡片；仅正文命中的，记缺口待人工复核
            if cov.get("paragraph_hits", 0) > 0:
                gaps.append(f"专题 {domain} 仅正文关键词命中、无章节标题证据，未生成卡片（待人工复核）")
            continue
        # 证据：标题块定位（页/段）
        evidence: list[dict] = []
        steps: list[str] = []
        for entry in toc:
            if entry["title"] not in titles:
                continue
            if entry.get("block_id") in seen_blocks:
                continue
            seen_blocks.add(entry.get("block_id", ""))
            evidence.append({
                "root_id": root_id,
                "source_id": source["source_id"],
                "sha256": source["sha256"],
                "locator": _locator_of({"locator": entry["locator"]}),
                "block_id": entry["block_id"],
            })
            # 该标题后的相邻段落（至下一标题前，上限 5 段）作步骤线索：只记定位与首句摘要
            idx = blocks.index(para_by_block.get(entry["block_id"], {})) if entry["block_id"] in para_by_block else -1
            collected = 0
            if idx >= 0:
                for nxt in blocks[idx + 1:]:
                    if nxt.get("kind") == "heading" and "toc" not in (nxt.get("flags") or []):
                        break
                    if nxt.get("kind") in ("paragraph", "list_item") and (nxt.get("text") or "").strip():
                        snippet = normalize_text(nxt["text"])[:160]
                        if snippet and snippet not in steps:
                            steps.append(snippet)
                        collected += 1
                        if collected >= 5:
                            break
        if not evidence:
            gaps.append(f"专题 {domain} 无定位证据，未生成卡片")
            continue
        # 残留扫描：旧工期承诺/楼号/年份等启发式线索（不自动清除，只登记）
        joined = " ".join(steps)
        residuals = scan_residuals(joined) if joined.strip() else []
        # 与本专题相关的参数（按键粗筛；无明确关联则留空数组并记原因）
        cards.append({
            "card_id": f"hist-{text_hash(source['source_id'] + ':' + domain)[:12]}",
            "topic": domain,
            "discipline": "construction-general",
            "applicability": [t for t in titles],
            "exclusions": [] if not residuals else [f"含历史残留线索 {len(residuals)} 处，须参数化后复核"],
            "steps": steps,
            "checks": [f"回查原件定位 {e['locator']}" for e in evidence[:3]],
            "parameters": params_all if domain in ("overview", "schedule_resources") else [],
            "evidence": evidence,
            "review_status": "draft",
            "identified_reason": reason,
            "residual_hits": residuals,
        })
    if not cards:
        gaps.append("已识别为施组但九专题均无标题证据，未生成卡片")
    return {"cards": cards, "coverage": coverage, "toc": toc, "parameters": params_all, "gaps": gaps, "identified": True}


def dedupe_mapping(records: list[dict]) -> dict:
    """精确重复映射：同 sha256 归一组，保留各自出处（不合并来源行）。"""
    by_sha: dict[str, list[dict]] = {}
    for r in records:
        sha = r.get("sha256") or ""
        if sha:
            by_sha.setdefault(sha, []).append(r)
    groups = []
    for sha, members in sorted(by_sha.items()):
        if len(members) < 2:
            continue
        groups.append({
            "sha256": sha,
            "group_id": "exact-" + sha[:10],
            "count": len(members),
            "source_ids": sorted(m["source_id"] for m in members),
            "root_ids": sorted({m.get("root_id", "") for m in members}),
        })
    return {"duplicate_groups": groups, "duplicate_group_count": len(groups),
            "files_in_duplicates": sum(g["count"] for g in groups)}


def validate_batch(out_dir: Path) -> dict:
    """校验已发布批次：行数/互斥状态/SHA/字段闭合。返回报告（不抛业务错，errors 列问题）。"""
    errors: list[str] = []
    sources_path = out_dir / "sources.jsonl"
    cards_path = out_dir / "cards.jsonl"
    manifest_path = out_dir / "manifest.json"
    if not sources_path.is_file():
        return {"ok": False, "errors": ["sources.jsonl 缺失"]}
    src_lines = [ln for ln in sources_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    sources: list[dict] = []
    for i, ln in enumerate(src_lines, 1):
        try:
            sources.append(json.loads(ln))
        except json.JSONDecodeError as exc:
            errors.append(f"sources.jsonl 第 {i} 行非 JSON: {exc}")
    statuses = Counter(s.get("status", "") for s in sources)
    for idx, s in enumerate(sources, 1):
        for field in ("root_id", "source_id", "sha256", "locator", "status", "reason"):
            if field not in s:
                errors.append(f"sources 第 {idx} 行 缺字段 {field}")
                break
        if s.get("status") not in PROCESS_STATUSES:
            errors.append(f"sources 第 {idx} 行 状态非法: {s.get('status')!r}")
        # 空哈希仅允许未读内容的登记行（占位/锁/逃逸/stat 失败/格式外/空文件）：
        # 这些行以空 source_id + locator.kind 明示未哈希，不伪造哈希。
        kind = (s.get("locator") or {}).get("kind", "")
        if not s.get("sha256") and kind in ("placeholder", "lock_temp", "symlink_escape", "stat_failed", "format_not_allowed", "empty"):
            pass
        elif not s.get("sha256"):
            errors.append(f"sources 第 {idx} 行 sha256 为空（未读内容行须以 locator.kind=placeholder/lock_temp 等明示）")
    # 互斥：(source_id, sha256, locator 摘要) 唯一。locator 摘要只取
    # rel_sha/kind/ext/size_bytes（忽略无关键），真实出处不同的重复件
    # locator 不同不误判；同一出处整行重复才计重复。摘要在批处理层
    # （history_batch._row_locator_digest/_checkpoint_key）同口径生成。
    # 空哈希登记行若缺 rel_sha（旧批历史行）：同 (kind,ext) 多件共用摘要
    # 属登记口径缺失而非真重复出处，单列警告不整批拒收，由后续批次
    # （登记行必带 rel_sha）消除；有 rel_sha 的同键重复仍为错误。
    seen: dict[str, int] = {}
    seen_meta: dict[str, int] = {}
    for s in sources:
        loc = s.get("locator") or {}
        digest_part = json.dumps(
            {k: loc.get(k) for k in ("rel_sha", "kind", "ext", "size_bytes") if k in loc},
            sort_keys=True, ensure_ascii=False,
        )
        key = (s.get("source_id", ""), (s.get("sha256") or "").lower(), digest_part)
        seen[str(key)] = seen.get(str(key), 0) + 1
        if not s.get("sha256") and "rel_sha" not in loc:
            seen_meta[str(key)] = seen_meta.get(str(key), 0) + 1
    dup_keys = [k for k, v in seen.items() if v > 1 and k not in seen_meta]
    dup_meta = [k for k, v in seen_meta.items() if v > 1]
    if dup_keys:
        errors.append(f"sources.jsonl 存在 {len(dup_keys)} 组重复 (source_id,sha256,locator摘要)，违反逐件唯一出处")
    if dup_meta:
        errors.append(
            f"sources.jsonl 存在 {len(dup_meta)} 组旧登记行摘要碰撞（缺 rel_sha 的格式外/占位行，非真重复出处，建议续批补 rel_sha 后消除）"
        )

    cards: list[dict] = []
    if cards_path.is_file():
        for i, ln in enumerate(cards_path.read_text(encoding="utf-8").splitlines(), 1):
            if not ln.strip():
                continue
            try:
                cards.append(json.loads(ln))
            except json.JSONDecodeError as exc:
                errors.append(f"cards.jsonl 第 {i} 行非 JSON: {exc}")
        for c in cards:
            for field in ("card_id", "topic", "discipline", "applicability", "exclusions", "steps", "checks", "parameters", "evidence", "review_status"):
                if field not in c:
                    errors.append(f"卡片 {c.get('card_id', '?')} 缺字段 {field}")
                    break
            ev = c.get("evidence") or []
            if not ev:
                errors.append(f"卡片 {c.get('card_id', '?')} evidence 为空")
            for e in ev:
                for f in ("root_id", "source_id", "sha256", "locator"):
                    if f not in e:
                        errors.append(f"卡片 {c.get('card_id', '?')} 证据缺 {f}")
                        break
            if c.get("review_status") not in ("draft", "blocked"):
                errors.append(f"卡片 {c.get('card_id', '?')} review_status 非法（默认 draft，隔离 blocked）: {c.get('review_status')!r}")
    manifest: dict = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"manifest.json 非 JSON: {exc}")
    else:
        errors.append("manifest.json 缺失")
    # manifest 行数与实际对账
    if manifest:
        for fname, actual in (("sources.jsonl", len(src_lines)), ("cards.jsonl", len(cards))):
            entry = (manifest.get("files") or {}).get(fname) or {}
            if entry.get("lines") not in (None, actual):
                errors.append(f"manifest {fname} 行数 {entry.get('lines')} 与实际 {actual} 不一致")
            if entry.get("sha256"):
                p = out_dir / fname
                if p.is_file():
                    digest = hashlib.sha256(p.read_bytes()).hexdigest()
                    if digest != entry["sha256"]:
                        errors.append(f"manifest {fname} sha256 与实际不一致")
    total = len(sources)
    status_sum = sum(statuses.get(s, 0) for s in PROCESS_STATUSES)
    return {
        "ok": not errors,
        "errors": errors,
        "sources_total": total,
        "status_counts": dict(statuses),
        "status_sum_ok": status_sum == total,
        "cards_total": len(cards),
        "generated_at": _now_iso(),
    }


HOLDOUT_EXCLUDED_REASON_MARKER = "留验冻结排除"


def publish_batch(
    out_dir: Path,
    sources: list[dict],
    cards: list[dict],
    *,
    batch_id: str,
    version: str = "1.0.0",
    holdout_excluded: int | None = None,
) -> dict:
    """原子发布一批：先写临时后替换，并写 manifest（行数/SHA/状态/缺口）。

    每批在独立子目录调用；旧批次可回退（保留已发布 manifest）。写入用 UTF-8。
    ``holdout_excluded`` 为本批按 C 组冻结清单排除的留验族件数；缺省时从
    sources reason 中含「留验冻结排除」标记的行计数（与批处理汇总一致）。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    def _write_jsonl(name: str, rows: list[dict]) -> dict:
        text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
        data = text.encode("utf-8")
        tmp = out_dir / (name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(out_dir / name)
        return {"lines": len(rows), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    files = {
        "sources.jsonl": _write_jsonl("sources.jsonl", sources),
        "cards.jsonl": _write_jsonl("cards.jsonl", cards),
    }
    statuses = Counter(s.get("status", "") for s in sources)
    gaps = Counter(s.get("reason", "") for s in sources if s.get("status") != "extracted")
    if holdout_excluded is None:
        holdout_excluded = sum(
            1 for s in sources if HOLDOUT_EXCLUDED_REASON_MARKER in (s.get("reason") or "")
        )
    manifest = {
        "contract_version": HISTORY_CONTRACT_VERSION,
        "batch_id": batch_id,
        "version": version,
        "generated_at": _now_iso(),
        "files": files,
        "sources_total": len(sources),
        "cards_total": len(cards),
        "status_counts": dict(statuses),
        "holdout_excluded": int(holdout_excluded),
        "holdout_excluded_note": "按C组冻结清单同sha256/source_id排除留验族，不生成卡片，不用留验样本调参",
        "gaps": dict(gaps.most_common(50)),
        "complete": True,
    }
    tmp = out_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(out_dir / "manifest.json")
    return manifest


__all__ = [
    "CONSTRUCTION_TITLE_MARKERS",
    "HISTORY_CONTRACT_VERSION",
    "HOLDOUT_EXCLUDED_REASON_MARKER",
    "NON_CONSTRUCTION_MARKERS",
    "PARAMETER_PATTERNS",
    "PROCESS_STATUSES",
    "TOPIC_DOMAINS",
    "TOPIC_KEYWORDS",
    "build_cards_for_source",
    "build_toc",
    "classify_source",
    "dedupe_mapping",
    "extract_parameters",
    "is_construction_plan",
    "is_construction_plan_from_body",
    "publish_batch",
    "topic_coverage",
    "validate_batch",
]
