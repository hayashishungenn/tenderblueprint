"""书籍卡片按招标调用（S31）：招标要求 → 方法卡选材 → 同源双模式草稿。

纯 Python API，无新 CLI。输入为招标要求清单（``req_id``/章/评分关联/主题/
部位/材料体系/适用条件/已有图纸清单/项目事实）与书籍内容来源（二选一）：

- 合成/内存卡片：S30 方法卡 dict 列表（``book_cards.make_card`` 产物）；
- 私有书籍内容包：S25a 发布版（库根、``current.json`` 或发布目录），
  经 ``card_to_module`` 入包的模块在读入时重构为卡片形状。

调用规则（任务书 S31）：先按专业/分部/部位/触发词定位候选卡，再按
``requires``/``excludes`` 筛适用条件，最后只取已审核可复用（``reusable``）
卡片进入正文；未命中、被排除、未复核、来源撤销、条件缺失一律写
``gaps``，不生成正文、不编造参数。同一选材与同一绑定正文同时生成
文字型 A4 章节与 16:9 图册页（块 ID 一致、正文不重写）；缺尺寸的
节点示意为原创 SVG 并标注「非施工详图」。

证据边界：每段/图题在内部表映射到 ``req_id``、卡片版本、块 ID、
证据页/区域与项目证据（图纸清单、已绑定事实键）。本模块不读原书、
不联网；来源撤销或包缺失时证据 ``availability`` 如实标为离线/缺失，
定位只来自卡片/包内登记，绝不冒充已回看原页。私有包资产走白名单
与哈希校验（复用 S25a ``validate_release``），公开合成包（``public_synthetic``）
拒绝一切随包资产；回退走 S25a ``rollback_release``。

布局（``out_dir`` 下）::

    source/document/   A4 工程（both 时）或 source/（单模式时同 compose 口径）
    source/visual/     16:9 工程
    internal/coverage.json   要求 → 卡片/块/页码
    internal/evidence.json   块 → 证据页/区域/项目证据/可用性
    internal/gaps.json       缺口（req_id、主题、缺什么、建议下一步）
    internal/conflicts.json  内部冲突表（矛盾详图两来源、卡片冲突、项目冲突）
    internal/pending.json    待核参数（受影响块、所需依据类型）

不修改 ``book_contracts``/``book_cards``/``package``/``album``/``compose``
既有语义，只复用其函数。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path, PurePosixPath

from ..resources import resource_root
from ..typesetting.album import render_main_typ, render_page_typ, slugify
from .album import load_module_workspace
from .book_cards import reusable_blockers, validate_card
from .modules import (
    ModuleDistillError,
    bind_parameters,
    compare_paragraphs,
    escape_typst_literal,
    find_parameters,
    transition_module,
    write_module_workspace,
)
from .package import (
    PackageError,
    build_release,
    rebuild_catalog,
    rollback_release,
    validate_release,
)

MODES = ("document", "visual", "both")
# 私有包随包资产后缀白名单（可执行类一律拒绝，另见 package 的执行类名单）。
ALLOWED_ASSET_SUFFIXES = frozenset(
    {".svg", ".png", ".jpg", ".jpeg", ".webp", ".typ", ".md", ".txt", ".json", ".csv"}
)
_VISUAL_ITEMS_PER_PAGE = 3


class BookSkillError(RuntimeError):
    """书籍调用错误，``code`` 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 招标要求归一化
# ---------------------------------------------------------------------------


def _first(data: dict, *keys):
    for key in keys:
        if isinstance(data, dict) and key in data and data[key] is not None:
            return data[key]
    return None


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "y", "是", "强制", "mandatory")
    return bool(value)


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


def _normalize_drawings(raw) -> list[dict]:
    out: list[dict] = []
    for item in raw or []:
        if isinstance(item, dict):
            out.append(
                {
                    "drawing_id": str(_first(item, "drawing_id", "id", "图号", "编号") or ""),
                    "name": str(_first(item, "name", "title", "名称", "图纸") or ""),
                }
            )
        elif isinstance(item, str) and item.strip():
            out.append({"drawing_id": "", "name": item.strip()})
    return out


def normalize_book_requirement(raw: dict, index: int = 0) -> dict:
    """归一单条招标要求；缺 ``req_id``/原文直接报错，不产半套请求。"""
    if not isinstance(raw, dict):
        raise BookSkillError("requirement_invalid", f"第 {index + 1} 条要求须为对象: {raw!r}", {"index": index})
    req_id = str(_first(raw, "req_id", "id", "requirement_id", "code") or "").strip()
    if not req_id:
        raise BookSkillError("requirement_invalid", f"第 {index + 1} 条要求缺少 req_id", {"index": index})
    text = str(_first(raw, "text", "原文", "content", "description", "title", "name") or "").strip()
    if not text:
        raise BookSkillError("requirement_invalid", f"要求 {req_id} 缺少原文（text）", {"req_id": req_id})
    title = str(_first(raw, "title", "theme", "主题", "name") or "").strip()
    criterion = _first(raw, "criterion_id", "criterion", "scoring_ref", "score_id", "评分关联", "评分项")
    criteria_refs = _as_str_list(_first(raw, "criterion_ids", "criteria_refs", "scoring_refs"))
    if criterion and str(criterion) not in criteria_refs:
        criteria_refs = [str(criterion)] + criteria_refs
    category = str(_first(raw, "category", "类别") or "").strip()
    mandatory_raw = _first(raw, "mandatory", "强制", "required", "is_mandatory")
    mandatory = _as_bool(mandatory_raw) if mandatory_raw is not None else category.upper() in ("MAND", "DISQ")
    return {
        "req_id": req_id,
        "text": text,
        "title": title,
        "theme": title or text[:24],
        "chapter": str(_first(raw, "chapter", "chapter_title", "target_section", "章节", "章") or "").strip(),
        "category": category,
        "mandatory": mandatory,
        "source_page": _first(raw, "source_page", "page", "来源页", "页码"),
        "criterion_id": str(criterion) if criterion else "",
        "criteria_refs": criteria_refs,
        "location": str(_first(raw, "location", "部位", "位置", "construction_location") or "").strip(),
        "material": str(_first(raw, "material", "material_system", "材料体系", "材料") or "").strip(),
        "conditions": _as_str_list(_first(raw, "conditions", "applicable_conditions", "适用条件")),
        "drawings": _normalize_drawings(_first(raw, "drawings", "drawing_list", "图纸清单", "已有图纸")),
        "topics": _as_str_list(_first(raw, "topics", "keywords", "主题词")),
        "card_ids": _as_str_list(_first(raw, "card_ids", "capability_ids", "module_ids", "cards")),
        "required_figures": _as_str_list(_first(raw, "required_figures", "figures", "所需图表")),
        "project_conflicts": copy.deepcopy(_first(raw, "project_conflicts", "conflicts", "项目冲突") or []),
        "parameters": copy.deepcopy(dict(_first(raw, "parameters", "facts", "项目事实") or {})),
    }


def expand_conditions(req: dict) -> list[str]:
    """由要求字段派生条件令牌（与 ``requires``/``excludes`` 短语对齐）。

    派生规则（显式、可审计）：材料非空→「材料体系已确定」，为空→
    「材料体系未定」；图纸清单非空→「节点详图已提供」，为空→
    「节点详图未提供」；部位含「地下室外墙」→「仅地下室外墙」；
    部位含「屋面」→「涉及屋面」（原文含「防水」时另加「涉及屋面防水」）。
    其余为要求自带 ``conditions`` 原样保留。
    """
    conditions: list[str] = []
    for cond in req.get("conditions") or []:
        if cond not in conditions:
            conditions.append(cond)
    derived = ["材料体系已确定"] if req.get("material") else ["材料体系未定"]
    derived.append("节点详图已提供" if req.get("drawings") else "节点详图未提供")
    location = str(req.get("location") or "")
    if "地下室外墙" in location:
        derived.append("仅地下室外墙")
    if "屋面" in location:
        derived.append("涉及屋面")
        if "防水" in (req.get("text") or "") + (req.get("theme") or "") + location:
            derived.append("涉及屋面防水")
    for cond in derived:
        if cond not in conditions:
            conditions.append(cond)
    return conditions


# ---------------------------------------------------------------------------
# 卡片定位与筛选
# ---------------------------------------------------------------------------


def _card_corpus(card: dict) -> dict:
    terms = card.get("terms") or {}
    phrases = [
        str(card.get("discipline") or ""),
        str(card.get("division") or ""),
        str(card.get("location") or ""),
        str(card.get("process") or ""),
        str(terms.get("canonical") or ""),
    ]
    phrases += [str(a) for a in (terms.get("aliases") or [])]
    phrases += [str(t) for t in (card.get("triggers") or [])]
    phrases += [str(p) for p in (card.get("plan_types") or [])]
    return {"phrases": [p for p in phrases if p.strip()]}


def _match_score(card: dict, req: dict) -> int:
    """专业/部位/触发词定位分：部位与分部命中权重最高（确定性子串匹配）。"""
    corpus = " ".join(
        [
            req.get("text") or "",
            req.get("theme") or "",
            req.get("location") or "",
            req.get("chapter") or "",
            req.get("material") or "",
            " ".join(req.get("topics") or []),
        ]
    )
    score = 0
    location = str(card.get("location") or "")
    req_location = str(req.get("location") or "")
    if location and req_location and (location in req_location or req_location in location):
        score += 5
    elif location and location in corpus:
        score += 3
    for phrase in _card_corpus(card)["phrases"]:
        if phrase == location:
            continue
        if phrase and phrase in corpus:
            score += 2
    for topic in req.get("topics") or []:
        if topic and topic in " ".join(_card_corpus(card)["phrases"]):
            score += 2
    return score


def card_applies(card: dict, req: dict, conditions: list[str]) -> dict:
    """适用条件判定：requires 须全满足、excludes 命中即排除。"""
    present = {str(c) for c in conditions}
    missing = [r for r in (card.get("requires") or []) if str(r) not in present]
    hit = [e for e in (card.get("excludes") or []) if str(e) in present]
    return {
        "capability_id": card.get("capability_id"),
        "applies": not missing and not hit,
        "missing_requires": missing,
        "hit_excludes": hit,
    }


def _evidence_sources(card: dict) -> list[str]:
    return sorted({str(ev.get("source_id")) for ev in (card.get("evidence") or []) if ev.get("source_id")})


def _figure_refs(card: dict) -> set[str]:
    return {
        str(ev.get("figure_ref"))
        for ev in (card.get("evidence") or [])
        if isinstance(ev, dict) and ev.get("figure_ref")
    }


class _ReleaseCard(dict):
    """只在本进程内保留已校验发布包的投影身份。普通 JSON 字段不授予信任。"""

    def __init__(self, card: dict):
        super().__init__(card)
        self._digest = self._fingerprint()

    def _fingerprint(self) -> bytes:
        return hashlib.sha256(json.dumps(self, sort_keys=True, ensure_ascii=False).encode("utf-8")).digest()

    def unchanged(self) -> bool:
        return self._digest == self._fingerprint()


def _check_unique_cards(cards: list[dict]) -> None:
    seen: set[str] = set()
    for card in cards:
        cap = str(card.get("capability_id") or "")
        if cap in seen:
            raise BookSkillError("duplicate_card", f"同一调用只允许一个版本的卡片: {cap}", {"capability_id": cap})
        seen.add(cap)


def _selection_blockers(card: dict) -> list[str]:
    # 原始证据和复核人只在建库端。脱敏卡的可信性来自包校验及入包前的完整复核。
    if isinstance(card, _ReleaseCard) and card.unchanged():
        return validate_card(card)
    return reusable_blockers(card)


def select_cards_for_requirement(
    req: dict,
    cards: list[dict],
    *,
    revoked_sources: set[str] | None = None,
) -> dict:
    """单条要求的定位→条件筛→复用筛；返回选用与逐卡排除原因（不写文件）。"""
    _check_unique_cards(cards)
    conditions = expand_conditions(req)
    revoked = set(revoked_sources or [])
    explicit = set(req.get("card_ids") or [])
    verdicts: list[dict] = []
    selected: list[str] = []
    for card in cards:
        cap = str(card.get("capability_id") or "")
        score = _match_score(card, req)
        applies = card_applies(card, req, conditions)
        conflicts = [
            str(c.get("detail") if isinstance(c, dict) else c)
            for c in ((card.get("review") or {}).get("conflicts") or [])
        ]
        revoked_hit = sorted(set(_evidence_sources(card)) & revoked)
        reasons: list[str] = []
        if explicit and cap not in explicit and score <= 0:
            reasons.append("未被显式指定且主题/部位未定位命中")
        elif not explicit and score <= 0:
            reasons.append("专业/部位/触发词未命中本要求")
        if revoked_hit:
            reasons.append(f"证据来源已撤销: {'、'.join(revoked_hit)}")
        if card.get("status") != "reusable":
            reasons.append(f"卡片状态 {card.get('status')} 非 reusable（已审核可复用才入正文）")
        else:
            reasons.extend(_selection_blockers(card))
        if conflicts:
            reasons.append(f"卡片存在未决冲突: {'；'.join(conflicts)}")
        if applies["missing_requires"]:
            reasons.append(f"缺少适用条件: {'、'.join(applies['missing_requires'])}")
        if applies["hit_excludes"]:
            reasons.append(f"命中排除条件: {'、'.join(applies['hit_excludes'])}")
        chosen = not reasons
        if chosen and cap not in selected:
            selected.append(cap)
        verdicts.append(
            {
                "capability_id": cap,
                "version": card.get("version"),
                "status": card.get("status"),
                "score": score,
                "applies": applies["applies"],
                "missing_requires": applies["missing_requires"],
                "hit_excludes": applies["hit_excludes"],
                "conflicts": conflicts,
                "revoked_sources": revoked_hit,
                "selected": chosen,
                "reasons": reasons,
                "missing_questions": list(card.get("missing_questions") or []),
            }
        )
    return {"conditions": conditions, "selected": selected, "verdicts": verdicts}


# ---------------------------------------------------------------------------
# 来源加载：内存卡片或 S25a 私有包
# ---------------------------------------------------------------------------


def _resolve_release_dir(path: Path) -> Path | None:
    if (path / "manifest.json").is_file():
        return path
    if path.name == "current.json" and path.parent.is_dir():
        doc = json.loads(path.read_text(encoding="utf-8"))
        version = str(doc.get("package_version") or doc.get("version") or "")
        return path.parent / "releases" / version if version else None
    if (path / "releases").is_dir() and (path / "current.json").is_file():
        doc = json.loads((path / "current.json").read_text(encoding="utf-8"))
        version = str(doc.get("package_version") or doc.get("version") or "")
        return path / "releases" / version if version else None
    if (path / "releases").is_dir():
        releases = sorted(p for p in (path / "releases").iterdir() if p.is_dir())
        return releases[-1] if releases else None
    return None


def _module_to_card(module: dict, texts: dict[str, str]) -> dict:
    """S25a 模块 → 卡片形状（包内重构；原卡审计字段以建库端为准）。"""
    topics = [str(t) for t in (module.get("topics") or [])]
    evidence_by_block: dict[str, dict] = {}
    blocks_out: list[dict] = []
    for block in module.get("blocks") or []:
        bid = str(block.get("id") or "")
        source_ids: list[str] = []
        sources = list(block.get("sources") or [])
        supplemental = (block.get("locator") or {}).get("supplemental_evidence") or []
        for index, src in enumerate([*sources, *supplemental]):
            if not isinstance(src, dict):
                continue
            locator = src.get("locator") or block.get("locator") or {}
            sid = str(src.get("source_id") or "")
            block_ref = str(locator.get("block_id") or "")
            page = locator.get("page")
            if "figure_ref" not in locator or not locator.get("edition") or not locator.get("region"):
                raise BookSkillError("card_evidence_missing", "包内证据缺图号字段、版次或区域，须从原卡重新建包")
            if block_ref not in evidence_by_block:
                evidence_by_block[block_ref] = {
                    "source_id": sid,
                    "edition": str(locator.get("edition") or ""),
                    "page_no": page,
                    "physical_page": page,
                    "region": copy.deepcopy(locator["region"]),
                    "figure_ref": locator["figure_ref"],
                    "block_id": block_ref,
                }
            if index < len(sources) and block_ref not in source_ids:
                source_ids.append(block_ref)
        blocks_out.append(
            {
                "id": bid,
                "category": "process",
                "text": texts.get(bid, ""),
                "order": len(blocks_out) + 1,
                "sources": source_ids,
            }
        )
    variables = []
    for param in module.get("parameters") or []:
        if isinstance(param, dict):
            var = copy.deepcopy(param)
            var.setdefault("layer", "project_binding")
            var.setdefault("is_example", False)
            var.setdefault("acceptance_basis", False)
            variables.append(var)
    return {
        "capability_id": str(module.get("module_id") or ""),
        "version": str(module.get("version") or "1.0.0"),
        "terms": {"canonical": topics[2] if len(topics) > 2 else (topics[0] if topics else ""), "aliases": []},
        "discipline": topics[0] if topics else "",
        "division": topics[1] if len(topics) > 1 else "",
        "location": topics[3] if len(topics) > 3 else (topics[-1] if topics else ""),
        "process": topics[2] if len(topics) > 2 else "",
        "plan_types": [],
        "triggers": list(topics),
        "requires": list(module.get("requires") or []),
        "excludes": list(module.get("excludes") or []),
        "missing_questions": [
            f"请核对参数「{p.get('label') or p.get('key')}」的项目依据（图纸/招标/清单）"
            for p in variables
        ],
        "variables": variables,
        "predecessors": [],
        "interfaces": [],
        "body_blocks": blocks_out,
        "checks": [],
        "failures": [],
        "corrective_actions": [],
        "records": [],
        "visual_intent": "原创节点示意（非施工详图，尺寸待图纸核定）",
        "related_cards": [],
        "evidence": list(evidence_by_block.values()),
        "review": copy.deepcopy(module.get("review") or {}),
        "validation": [],
        "status": str(module.get("status") or "candidate"),
    }


def validate_book_assets(release_dir: Path | str, package_kind: str | None = None) -> dict:
    """私有包资产白名单+哈希校验；公开合成包拒绝一切随包资产。

    复用 S25a ``validate_release``（manifest 哈希、未登记资产、符号链接
    等）；本函数追加包型口径：``public_synthetic`` 且资产非空即拒绝，
    私有包资产后缀须在白名单内。返回 ``{ok, errors, assets, ...}``。
    """
    release = Path(release_dir)
    report = validate_release(release)
    errors: list[dict] = [dict(e) for e in (report.get("errors") or [])]
    kind = package_kind or report.get("package_kind")
    manifest_assets = report.get("assets") or {}
    if kind == "public_synthetic" and manifest_assets:
        errors.append(
            {
                "code": "public_asset_forbidden",
                "path": "assets/",
                "detail": "公开合成包拒绝随包资产（只发布文本卡片）",
            }
        )
    for rel in sorted(manifest_assets):
        suffix = Path(rel).suffix.lower()
        if suffix not in ALLOWED_ASSET_SUFFIXES:
            errors.append(
                {
                    "code": "asset_not_whitelisted",
                    "path": rel,
                    "detail": f"资产后缀 {suffix!r} 不在白名单 {sorted(ALLOWED_ASSET_SUFFIXES)} 内",
                }
            )
        if not PurePosixPath(rel).as_posix().startswith("assets/"):
            errors.append({"code": "asset_path_unsafe", "path": rel, "detail": "资产不在 assets/ 下"})
    return {
        "ok": not errors,
        "package_kind": kind,
        "package_version": report.get("package_version"),
        "assets": copy.deepcopy(manifest_assets),
        "errors": errors,
        "available_module_ids": list(report.get("available_module_ids") or []),
    }


def load_cards_from_source(source, *, expected_kind: str | None = None) -> dict:
    """加载卡片来源：内存卡片列表/字典，或 S25a 私有包路径。

    包路径不存在或包型不符时只返回缺口（``cards`` 为空），绝不用公开
    样例填充私有项目。返回 ``{cards, source_info, gaps, assets_report}``。
    """
    # 显式要求私有包时，只接受可以重新校验清单和文件哈希的发布路径。
    # 不信任调用方给内存卡自填的 package_kind 或 assets_report。
    if isinstance(source, dict) and source.get("expected_kind") == "private":
        expected_kind = "private"
    raw_cards = source.get("cards") if isinstance(source, dict) else source
    if isinstance(raw_cards, list):
        if expected_kind == "private":
            return {
                "cards": [],
                "source_info": {"kind": "synthetic_cards", "count": 0, "package_kind": ""},
                "gaps": [{
                    "code": "package_kind_mismatch",
                    "req_id": "",
                    "theme": "书籍内容包",
                    "detail": "要求私有包时，内存卡片缺少可核验的发布清单",
                    "needed_materials": ["可校验的私有书籍内容包"],
                    "next_step": "指定私有包库根或发布目录后重新加载",
                }],
                "assets_report": None,
            }
        cards = [copy.deepcopy(c) for c in raw_cards if isinstance(c, dict)]
        declared = source.get("package_kind") if isinstance(source, dict) else None
        kind = "public_synthetic" if declared == "public_synthetic" else expected_kind or ""
        return {
            "cards": cards,
            "source_info": {"kind": "synthetic_cards", "count": len(cards), "package_kind": kind},
            "gaps": [],
            "assets_report": None,
        }
    if isinstance(source, dict):
        nested = _first(source, "package", "path", "workspace", "dir")
        if nested is not None:
            return load_cards_from_source(
                nested, expected_kind=expected_kind or _first(source, "expected_kind", "package_kind")
            )
        raise BookSkillError("source_invalid", "source 字典须含 cards 或 package/path", {})
    # 路径：S25a 私有包
    path = Path(str(source)).expanduser()
    if not path.exists():
        return {
            "cards": [],
            "source_info": {"kind": "package_missing", "package_kind": expected_kind or ""},
            "gaps": [
                {
                    "code": "package_missing",
                    "req_id": "",
                    "theme": "书籍内容包",
                    "detail": "期望的书籍内容包路径不存在；证据定位显示离线，不以公开样例填充",
                    "needed_materials": ["私有书籍内容包（S25a 发布版）或合成卡清单"],
                    "next_step": "恢复私有包后重跑调用；本轮只记缺口，纯模板流程可继续",
                }
            ],
            "assets_report": None,
        }
    release_dir = _resolve_release_dir(path)
    if release_dir is None or not release_dir.is_dir():
        return {
            "cards": [],
            "source_info": {"kind": "package_invalid", "package_kind": expected_kind or ""},
            "gaps": [
                {
                    "code": "package_invalid",
                    "req_id": "",
                    "theme": "书籍内容包",
                    "detail": "路径无法定位 S25a 发布版（缺 manifest.json/current.json 指针）",
                    "needed_materials": ["合法 S25a 发布目录或库根"],
                    "next_step": "按 S25a 发布规范重建包后重跑",
                }
            ],
            "assets_report": None,
        }
    assets_report = validate_book_assets(release_dir)
    actual_kind = assets_report.get("package_kind")
    if expected_kind and actual_kind != expected_kind:
        gap = {
            "code": "package_kind_mismatch",
            "req_id": "",
            "theme": "书籍内容包",
            "detail": f"期望包型 {expected_kind}，实际 {actual_kind}；拒绝以其他类型包填充本项目",
            "needed_materials": [f"{expected_kind} 类型的书籍内容包"],
            "next_step": "改用与项目期望一致的包后重跑；公共合成包不得替代私有包",
        }
        return {
            "cards": [],
            "source_info": {"kind": "package", "package_kind": actual_kind, "package_version": assets_report.get("package_version")},
            "gaps": [gap],
            "assets_report": assets_report,
        }
    if actual_kind == "public_synthetic" and assets_report.get("assets"):
        gap = {
            "code": "public_asset_forbidden",
            "req_id": "",
            "theme": "书籍内容包",
            "detail": "公开合成包含随包资产，拒绝加载（只发布文本卡片）",
            "needed_materials": ["无资产的公开合成包或私有白名单资产包"],
            "next_step": "移除公开包资产或改发私有包后重跑",
        }
        return {
            "cards": [],
            "source_info": {"kind": "package", "package_kind": actual_kind, "package_version": assets_report.get("package_version")},
            "gaps": [gap],
            "assets_report": assets_report,
        }
    if not assets_report["ok"]:
        raise BookSkillError("package_validation_failed", "发布包校验失败，拒绝加载", {"errors": assets_report["errors"]})
    try:
        rebuilt = rebuild_catalog(release_dir)
    except PackageError as exc:
        raise BookSkillError(exc.code, str(exc), exc.details) from exc
    try:
        loaded = load_module_workspace(release_dir)
    except Exception as exc:  # AlbumError 等：包已通过 validate 时不应至此
        raise BookSkillError("package_invalid", f"包内模块不可读: {exc}", {}) from exc
    available = set(rebuilt.get("available_module_ids") or [])
    cards = [
        _ReleaseCard(_module_to_card(m, loaded["texts_by_module"].get(str(m.get("module_id")), {})))
        for m in loaded["modules"]
        if str(m.get("module_id")) in available
    ]
    return {
        "cards": cards,
        "source_info": {
            "kind": "package",
            "package_version": rebuilt.get("package_version"),
            "package_kind": actual_kind,
            "available_module_ids": sorted(available),
            "revoked_module_ids": list(rebuilt.get("revoked_module_ids") or []),
        },
        "gaps": [],
        "assets_report": assets_report,
    }


# ---------------------------------------------------------------------------
# 规划：选材 → 绑定 → 证据/缺口/冲突（纯计算，不写文件）
# ---------------------------------------------------------------------------


def _card_module_like(card: dict) -> dict:
    params = []
    for var in card.get("variables") or []:
        if not isinstance(var, dict) or not var.get("key"):
            continue
        params.append(
            {
                "key": str(var["key"]),
                "label": str(var.get("label") or var["key"]),
                "type": str(var.get("type") or "text"),
                "source": str(var.get("source") or "pending"),
                "missing": str(var.get("missing") or "pending"),
                "required": bool(var.get("required", True)),
                "unit": str(var.get("unit") or ""),
                **({"values": list(var["values"])} if var.get("values") else {}),
                **({"description": str(var["description"])} if var.get("description") else {}),
            }
        )
    return {
        "module_id": str(card.get("capability_id") or ""),
        "parameters": params,
        "blocks": [{"id": str(b.get("id"))} for b in (card.get("body_blocks") or []) if isinstance(b, dict)],
    }


def _detect_card_conflicts(selected_cards: list[dict], req: dict) -> tuple[list[dict], set[str]]:
    """同部位同图号的已选卡文本不可合并 → 冲突（两来源进内部表）。

    返回 ``(conflicts, conflicting_capabilities)``；冲突卡整卡退出正文，
    不拼接、不选边。
    """
    conflicts: list[dict] = []
    conflicting: set[str] = set()
    selected_cards = sorted(selected_cards, key=lambda card: card["capability_id"])
    for i, left in enumerate(selected_cards):
        for right in selected_cards[i + 1 :]:
            loc_l, loc_r = str(left.get("location") or ""), str(right.get("location") or "")
            if not loc_l or not loc_r or not (loc_l in loc_r or loc_r in loc_l):
                continue
            shared_refs = sorted(_figure_refs(left) & _figure_refs(right))
            if not shared_refs:
                continue
            left_texts = [str(b.get("text") or "") for b in (left.get("body_blocks") or [])]
            right_texts = [str(b.get("text") or "") for b in (right.get("body_blocks") or [])]
            pair_conflict = False
            for lt in left_texts:
                for rt in right_texts:
                    compared = compare_paragraphs(lt, rt)
                    if not compared["exact_equal"] and compared["differences"] and not compared["merge_allowed"]:
                        pair_conflict = True
                        break
                if pair_conflict:
                    break
            if not pair_conflict:
                continue
            conflicting.add(str(left.get("capability_id")))
            conflicting.add(str(right.get("capability_id")))
            conflicts.append(
                {
                    "req_id": req["req_id"],
                    "code": "node_detail_conflict",
                    "detail": f"同部位（{loc_l}）同图号 {'、'.join(shared_refs)} 两来源做法不一致，两处来源均登记、整卡退出正文，待澄清后定夺",
                    "sources": [
                        {
                            "capability_id": left.get("capability_id"),
                            "version": left.get("version"),
                            "block_ids": [str(b.get("id")) for b in (left.get("body_blocks") or [])],
                            "evidence": [
                                {"source_id": ev.get("source_id"), "page_no": ev.get("page_no"), "block_id": ev.get("block_id")}
                                for ev in sorted(left.get("evidence") or [], key=lambda e: e["block_id"])
                            ],
                        },
                        {
                            "capability_id": right.get("capability_id"),
                            "version": right.get("version"),
                            "block_ids": [str(b.get("id")) for b in (right.get("body_blocks") or [])],
                            "evidence": [
                                {"source_id": ev.get("source_id"), "page_no": ev.get("page_no"), "block_id": ev.get("block_id")}
                                for ev in sorted(right.get("evidence") or [], key=lambda e: e["block_id"])
                            ],
                        },
                    ],
                }
            )
    return conflicts, conflicting


def plan_book_skill(
    request: dict | list,
    cards: list[dict] | dict | str | Path | None = None,
    *,
    source=None,
    expected_kind: str | None = None,
    project_facts: dict | None = None,
    evidence_online: bool = True,
    revoked_sources: set[str] | None = None,
    base_dir: Path | str | None = None,
) -> dict:
    """调用规划（纯计算）：定位→筛条件→复用筛→绑定→证据/缺口/冲突。

    ``request`` 为含 ``requirements`` 的 dict，或直接的要求列表；顶层可带
    ``tender``（标题/明暗标）、``mode``、``parameters``/``project_facts``、
    ``source``、``evidence_online``、``revoked_sources``。
    """
    if isinstance(request, list):
        data: dict = {"requirements": request}
    elif isinstance(request, dict):
        data = request
    else:
        raise BookSkillError("request_invalid", "request 须为 dict 或要求列表", {})

    req_raws = _first(data, "requirements", "items", "要求清单") or []
    if not isinstance(req_raws, list):
        raise BookSkillError("request_invalid", "requirements 须为列表", {})
    requirements = [normalize_book_requirement(r, i) for i, r in enumerate(req_raws)]
    seen: set[str] = set()
    for req in requirements:
        if req["req_id"] in seen:
            raise BookSkillError("request_invalid", f"req_id 重复: {req['req_id']}", {"req_id": req["req_id"]})
        seen.add(req["req_id"])

    tender_raw = _first(data, "tender", "tender_info", "招标基本信息") or {}
    if not isinstance(tender_raw, dict):
        tender_raw = {}
    bid_mode_raw = str(_first(tender_raw, "bid_mode", "明暗标") or _first(data, "bid_mode") or "bright").strip()
    bid_mode = {"bright": "bright", "明标": "bright", "anonymous": "anonymous", "暗标": "anonymous"}.get(
        bid_mode_raw
    ) or {"bright": "bright", "anonymous": "anonymous"}.get(bid_mode_raw.lower())
    if bid_mode is None:
        raise BookSkillError("bid_mode_invalid", f"未知明暗标 bid_mode: {bid_mode_raw!r}", {"bid_mode": bid_mode_raw})
    mode_raw = str(_first(data, "mode", "modes", "模式") or "both").strip()
    mode_alias = {"document": "document", "文字型": "document", "visual": "visual", "图册型": "visual",
                  "图片型": "visual", "both": "both", "双模式": "both"}
    mode = mode_alias.get(mode_raw) or mode_alias.get(mode_raw.lower())
    if mode is None:
        raise BookSkillError("mode_invalid", f"未知模式 mode: {mode_raw!r}（支持 document/visual/both）", {"mode": mode_raw})

    facts: dict = {}
    facts.update(copy.deepcopy(dict(_first(data, "parameters", "facts", "project_facts", "项目事实") or {})))
    facts.update(copy.deepcopy(dict(project_facts or {})))

    online = _as_bool(_first(data, "evidence_online"), evidence_online)
    revoked = set(revoked_sources or []) | {str(s) for s in _as_str_list(_first(data, "revoked_sources", "撤销来源"))}

    src = source if source is not None else cards
    if src is None:
        src = _first(data, "source", "package", "cards")
    if src is None:
        raise BookSkillError("source_missing", "未给出书籍卡片或内容包来源（cards/source）", {})
    requested_kind = _first(data, "expected_kind", "package_kind")
    expected_kind = "private" if requested_kind == "private" else expected_kind or requested_kind
    loaded = load_cards_from_source(src, expected_kind=str(expected_kind) if expected_kind else None)
    all_cards: list[dict] = loaded["cards"]
    _check_unique_cards(all_cards)
    by_cap = {str(c.get("capability_id")): c for c in all_cards}

    tender = {
        "title": str(_first(tender_raw, "title", "标题", "name") or _first(data, "title") or "技术标"),
        "subtitle": str(_first(tender_raw, "subtitle", "副标题") or ""),
        "tenderer": str(_first(tender_raw, "tenderer", "投标人") or ""),
        "date": str(_first(tender_raw, "date", "日期") or ""),
        "bid_mode": bid_mode,
        "synthetic": _as_bool(_first(data, "synthetic")),
    }

    gaps: list[dict] = [dict(g) for g in (loaded.get("gaps") or [])]
    conflicts: list[dict] = []
    pending_all: list[dict] = []
    evidence_map: list[dict] = []
    req_coverage: list[dict] = []
    bound_blocks: dict[str, str] = {}
    delivered_by_req: dict[str, list[dict]] = {}
    owners: dict[str, str] = {}  # bound text -> qualified id（正文只完整呈现一次）

    for req in requirements:
        req_facts = dict(facts)
        req_facts.update({k: v for k, v in (req.get("parameters") or {}).items()})
        selection = select_cards_for_requirement(req, all_cards, revoked_sources=revoked)
        selected_caps = list(selection["selected"])
        selected_cards = [by_cap[c] for c in selected_caps if c in by_cap]

        # 项目资料明确指向的卡片退出；缺少可定位卡片时阻断本条全部候选。
        project_blocked: set[str] = set()
        for item in req.get("project_conflicts") or []:
            if isinstance(item, dict):
                conflicts.append(
                    {
                        "req_id": req["req_id"],
                        "code": str(item.get("code") or "project_conflict"),
                        "detail": str(item.get("detail") or item.get("说明") or "项目资料与卡片不一致，列澄清项"),
                        "sources": copy.deepcopy(item.get("sources") or []),
                        "location": str(item.get("location") or req.get("location") or ""),
                    }
                )
            elif str(item).strip():
                conflicts.append(
                    {"req_id": req["req_id"], "code": "project_conflict", "detail": str(item), "sources": [], "location": req.get("location") or ""}
                )
            else:
                continue
            refs = list(conflicts[-1]["sources"]) + [item]
            affected = {
                str(ref.get("capability_id"))
                for ref in refs if isinstance(ref, dict) and ref.get("capability_id")
            }
            project_blocked.update(affected.intersection(selected_caps) or selected_caps)

        card_conflicts, conflicting_caps = _detect_card_conflicts(selected_cards, req)
        conflicts.extend(card_conflicts)
        conflicting_caps.update(project_blocked)
        if conflicting_caps:
            selected_caps = [c for c in selected_caps if c not in conflicting_caps]
            for cap in sorted(conflicting_caps):
                for verdict in selection["verdicts"]:
                    if verdict["capability_id"] == cap:
                        verdict["selected"] = False
                        verdict["reasons"].append("项目资料或同图号做法冲突，整卡退出正文（见内部冲突表）")

        delivered: list[dict] = []
        req_pending: list[dict] = []
        excluded_blocks: list[str] = []
        for cap in selected_caps:
            card = by_cap[cap]
            module_like = _card_module_like(card)
            param_keys = {p["key"] for p in module_like["parameters"]}
            texts = {
                str(b.get("id")): str(b.get("text") or "")
                for b in (card.get("body_blocks") or [])
                if isinstance(b, dict) and str(b.get("id") or "")
            }
            try:
                bound = bind_parameters(module_like, texts, req_facts)
            except ModuleDistillError as exc:
                # missing=block 等阻断：参数停止绑定，该卡块退出并登记待核。
                req_pending.append(
                    {
                        "key": str(exc.details.get("param") or ""),
                        "label": str(exc.details.get("param") or "必填参数"),
                        "blocks": [f"{cap}/{b}" for b in texts],
                        "needed_from": "项目图纸/招标/清单",
                        "reason": str(exc),
                        "capability_id": cap,
                        "affected_req_ids": [req["req_id"]],
                    }
                )
                excluded_blocks.extend(f"{cap}/{b}" for b in texts)
                continue
            bound_texts = dict(bound["texts"])
            for item in bound.get("pending") or []:
                entry = dict(item)
                entry["capability_id"] = cap
                entry["blocks"] = [f"{cap}/{b}" for b in (item.get("blocks") or [])]
                entry["affected_req_ids"] = [req["req_id"]]
                req_pending.append(entry)
            excluded_blocks.extend(f"{cap}/{b}" for b in (bound.get("excluded_blocks") or []))
            evidence_by_block = {
                str(ev.get("block_id")): ev for ev in (card.get("evidence") or []) if isinstance(ev, dict)
            }
            for block in card.get("body_blocks") or []:
                if not isinstance(block, dict):
                    continue
                bid = str(block.get("id") or "")
                if bid not in bound_texts:
                    continue
                if block.get("unbacked_numbers"):
                    excluded_blocks.append(f"{cap}/{bid}")
                    conflicts.append(
                        {
                            "req_id": req["req_id"],
                            "code": "unbacked_numbers",
                            "detail": f"正文块 {cap}/{bid} 含无页块支撑数值 {list(block.get('unbacked_numbers') or [])}，退出正文待核",
                            "sources": [{"capability_id": cap, "block_id": bid}],
                            "location": str(card.get("location") or ""),
                        }
                    )
                    continue
                qualified = f"{cap}/{bid}"
                text = bound_texts[bid]
                norm_key = " ".join(str(text).split())
                suppressed_by = owners.get(norm_key)
                if suppressed_by is not None and suppressed_by != qualified:
                    continue
                owners.setdefault(norm_key, qualified)
                bound_blocks[qualified] = text
                facts_used = sorted({k for k in find_parameters(str(block.get("text") or "")) if k in req_facts})
                ev_entries: list[dict] = []
                for sid in block.get("sources") or []:
                    ev = evidence_by_block[str(sid)]
                    revoked_ev = str(ev.get("source_id") or "") in revoked
                    availability = "offline" if (revoked_ev or not online) else "in_package"
                    ev_entries.append(
                        {
                            "source_id": ev["source_id"],
                            "edition": ev.get("edition") or "",
                            "page_no": ev.get("page_no") if isinstance(ev.get("page_no"), int) else None,
                            "region": copy.deepcopy(ev.get("region")) if ev.get("region") is not None else None,
                            "block_id": str(sid),
                            "availability": availability,
                            "lookup_note": (
                                "来源已撤销/断开，定位来自包内登记，未回看原页"
                                if availability == "offline"
                                else "定位来自卡片/包内登记，未回看原书"
                            ),
                        }
                    )
                delivered.append(
                    {
                        "capability_id": cap,
                        "card_version": card.get("version"),
                        "block_id": bid,
                        "qualified_id": qualified,
                        "category": str(block.get("category") or ""),
                        "text": text,
                        "snippet": " ".join(str(text).split())[:48],
                        "source_block_ids": [str(s) for s in (block.get("sources") or [])],
                        "evidence": ev_entries,
                        "project_evidence": {
                            "drawings": copy.deepcopy(req.get("drawings") or []),
                            "facts_used": facts_used,
                        },
                        "req_id": req["req_id"],
                    }
                )
                evidence_map.append(
                    {
                        "req_id": req["req_id"],
                        "capability_id": cap,
                        "card_version": card.get("version"),
                        "block_id": bid,
                        "qualified_id": qualified,
                        "source_block_ids": [str(s) for s in (block.get("sources") or [])],
                        "evidence": ev_entries,
                        "project_evidence": {
                            "drawings": copy.deepcopy(req.get("drawings") or []),
                            "facts_used": facts_used,
                            "criterion_id": req.get("criterion_id") or "",
                            "criteria_refs": list(req.get("criteria_refs") or []),
                        },
                    }
                )

        pending_all.extend(req_pending)
        delivered_by_req[req["req_id"]] = delivered

        req_conflict_hit = any(c["req_id"] == req["req_id"] for c in conflicts)
        top_questions: list[str] = []
        for verdict in selection["verdicts"]:
            if verdict["score"] > 0 or verdict["capability_id"] in (req.get("card_ids") or []):
                for question in verdict.get("missing_questions") or []:
                    if question not in top_questions:
                        top_questions.append(question)
        if not delivered:
            if not selected_caps and not conflicting_caps:
                code = "no_matching_card"
                reason = "无条件适用、已审核可复用的书籍卡片"
                needed = [f"「{req['theme']}」的可复用卡片（适用/排除条件、证据页块、复核记录）"]
                if top_questions:
                    needed.append("图纸核对问题：" + "；".join(top_questions))
                next_step = "核对下列追问后补卡重跑；本轮只记缺口，不生成正文或空标题章"
            elif conflicting_caps and not selected_caps:
                code = "conflict_blocked"
                reason = "项目资料或同图号做法冲突，整卡退出正文（见内部冲突表）"
                needed = ["矛盾节点详图的澄清结论（以哪一来源为准、适用范围）"]
                next_step = "澄清冲突并定夺依据后重跑；禁止拼接两来源参数"
            else:
                code = "no_usable_blocks"
                reason = "匹配卡片无可用内容块（参数缺失停止绑定或块被排除）"
                needed = [f"「{req['theme']}」缺失参数的项目依据（见 pending）"]
                if top_questions:
                    needed.append("图纸核对问题：" + "；".join(top_questions))
                next_step = "补齐参数依据后重跑；参数缺失不得沿用书内示例值或历史旧值"
            gaps.append(
                {
                    "req_id": req["req_id"],
                    "theme": req["theme"],
                    "text": req["text"],
                    "mandatory": bool(req.get("mandatory")),
                    "criterion_id": req.get("criterion_id") or "",
                    "criteria_refs": list(req.get("criteria_refs") or []),
                    "code": code,
                    "reason": reason,
                    "needed_materials": needed,
                    "next_step": next_step,
                    "missing_questions": top_questions,
                }
            )
            status = "mandatory_gap" if req.get("mandatory") else "gap"
        else:
            status = "partial" if (req_pending or req_conflict_hit) else "responded"
            if req.get("mandatory") and status == "partial":
                status = "mandatory_partial"

        req_coverage.append(
            {
                "req_id": req["req_id"],
                "text": req["text"],
                "theme": req["theme"],
                "chapter": req.get("chapter") or "",
                "location": req.get("location") or "",
                "material": req.get("material") or "",
                "mandatory": bool(req.get("mandatory")),
                "criterion_id": req.get("criterion_id") or "",
                "criteria_refs": list(req.get("criteria_refs") or []),
                "source_page": req.get("source_page"),
                "conditions": selection["conditions"],
                "selected_cards": selected_caps,
                "verdicts": selection["verdicts"],
                "blocks": [
                    {
                        "capability_id": b["capability_id"],
                        "card_version": b["card_version"],
                        "block_id": b["block_id"],
                        "qualified_id": b["qualified_id"],
                        "snippet": b["snippet"],
                    }
                    for b in delivered
                ],
                "excluded_blocks": excluded_blocks,
                "status": status,
                "pages": {},
            }
        )

    summary = {
        "requirements": len(req_coverage),
        "responded": sum(1 for c in req_coverage if c["status"] == "responded"),
        "partial": sum(1 for c in req_coverage if c["status"] in ("partial", "mandatory_partial")),
        "gap": sum(1 for c in req_coverage if c["status"] in ("gap", "mandatory_gap")),
        "mandatory_gap_req_ids": [c["req_id"] for c in req_coverage if c["status"] == "mandatory_gap"],
        "mandatory_partial_req_ids": [c["req_id"] for c in req_coverage if c["status"] == "mandatory_partial"],
        "pending_parameters": len(pending_all),
        "gaps": len(gaps),
        "conflicts": len(conflicts),
        "delivered_blocks": len(bound_blocks),
    }
    return {
        "request": {"tender": tender, "mode": mode, "requirements": requirements},
        "tender": tender,
        "mode": mode,
        "modes": ["document", "visual"] if mode == "both" else [mode],
        "source_info": loaded.get("source_info") or {},
        "requirements": req_coverage,
        "delivered_by_req": delivered_by_req,
        "bound_blocks": bound_blocks,
        "evidence": evidence_map,
        "gaps": gaps,
        "conflicts": conflicts,
        "pending": pending_all,
        "summary": summary,
        "complete": bool(req_coverage) and summary["responded"] == len(req_coverage) and not conflicts,
        "blocked": bool(summary["mandatory_gap_req_ids"] or summary["mandatory_partial_req_ids"]),
        "evidence_online": online,
        "revoked_sources": sorted(revoked),
        "_cards": all_cards,
    }


# ---------------------------------------------------------------------------
# 原创节点示意（SVG）：缺尺寸只示意，图注标注非施工详图
# ---------------------------------------------------------------------------


def build_node_schematic_svg(req: dict, delivered: list[dict]) -> str:
    """原创屋面穿出构件节点示意 SVG（合成绘制，不复制原书图）。

    只表达构造层次相对关系，不标尺寸数值；图内与图注均标注
    「非施工详图（尺寸待图纸核定）」。``delivered`` 仅用于图注块号。
    """
    from xml.sax.saxutils import escape as xml_escape

    location = xml_escape(str(req.get("location") or "屋面穿出构件"))
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 470" '
        'font-family="Source Han Sans, Noto Sans SC, SimHei, sans-serif">',
        '<rect x="0" y="0" width="1200" height="470" fill="#F4F6F8"/>',
        '<rect x="80" y="300" width="1040" height="55" fill="#D9E4EE" stroke="#12304A" stroke-width="3"/>'
        '<text x="600" y="335" text-anchor="middle" font-size="24" fill="#12304A">结构基层</text>',
        '<rect x="80" y="255" width="1040" height="45" fill="#EEF4FA" stroke="#12304A" stroke-width="3"/>'
        '<text x="600" y="285" text-anchor="middle" font-size="22" fill="#12304A">附加层（范围与宽度待图纸核定）</text>',
        '<rect x="80" y="205" width="1040" height="50" fill="#FFFFFF" stroke="#12304A" stroke-width="3"/>'
        '<text x="600" y="238" text-anchor="middle" font-size="22" fill="#12304A">防水层</text>',
        '<rect x="520" y="95" width="160" height="210" fill="#FDF1E7" stroke="#C25B3A" stroke-width="3"/>'
        f'<text x="600" y="195" text-anchor="middle" font-size="22" fill="#7A3E12">{location}</text>',
        '<rect x="470" y="180" width="260" height="40" fill="#F1F6F2" stroke="#1F3D2E" stroke-width="3"/>'
        '<text x="600" y="208" text-anchor="middle" font-size="18" fill="#1F3D2E">收头密封封边（待核）</text>',
        '<text x="600" y="392" text-anchor="middle" font-size="22" fill="#12304A">原创节点示意（非施工详图）</text>',
        '<text x="600" y="422" text-anchor="middle" font-size="16" fill="#8FA6BA">不按比例 · 尺寸、标高与构造层次待项目图纸核定 · 合成示意</text>',
        "</svg>",
    ]
    return "\n".join(parts)


def _step_label(text: str) -> str:
    first = re.split(r"[，。；！？\n]", str(text).strip(), maxsplit=1)[0].strip()
    return first[:12] if first else "施工步骤"


# ---------------------------------------------------------------------------
# Typst 工程渲染（两模式共用同一 bound_blocks）
# ---------------------------------------------------------------------------


def _render_document_files(plan: dict) -> dict[str, str | bytes]:
    tender = plan["tender"]
    anonymous = tender["bid_mode"] == "anonymous"
    esc = escape_typst_literal
    files: dict[str, str | bytes] = {}
    rendered_reqs = [c for c in plan["requirements"] if plan["delivered_by_req"].get(c["req_id"])]
    for index, cov in enumerate(rendered_reqs, 1):
        slug = slugify(cov["theme"]) if slugify(cov["theme"]) != "page" else f"req-{index:02d}"
        cov["_file"] = f"{index:02d}-{slug}.typ"

    main_lines = [
        "// TenderBlueprint 文字型工程入口（S31 书籍卡片调用，可复制到仓库外，只需 Typst 与系统字体）",
        "// 编译：在本目录执行 `typst compile main.typ`。",
        "",
        '#import "base.typ": tb-document',
        "",
        "#show: tb-document.with(",
        f"  title: {json.dumps(tender['title'] or '技术标', ensure_ascii=False)},",
        f"  subtitle: {json.dumps(tender['subtitle'] or '', ensure_ascii=False)},",
        f"  tenderer: {json.dumps('' if anonymous else tender['tenderer'], ensure_ascii=False)},",
        f"  date: {json.dumps(tender['date'], ensure_ascii=False)},",
        f"  anonymous: {'true' if anonymous else 'false'},",
        f"  header-text: {json.dumps('' if anonymous else (tender['title'] or ''), ensure_ascii=False)},",
        '  page-numbering: "1",',
        '  paper: "a4",',
        "  landscape: false,",
        '  margin-x: 2.5,',
        '  margin-y: 2.5,',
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
    ]
    for cov in rendered_reqs:
        main_lines.append(
            '#metadata((req_id: '
            + json.dumps(cov["req_id"], ensure_ascii=False)
            + ", title: "
            + json.dumps(cov["theme"], ensure_ascii=False)
            + "))"
        )
        main_lines.append(f'#include "chapters/{cov["_file"]}"')
        main_lines.append("")

    pending_by_block: dict[str, list[dict]] = {}
    for item in plan["pending"]:
        for qualified in item.get("blocks") or []:
            pending_by_block.setdefault(str(qualified), []).append(item)

    for cov in rendered_reqs:
        lines = [
            "// S31 文字型章节：由 distill.book_skill 按招标要求与卡片绑定正文生成。",
            '#import "../components.typ": *',
            '#import "../base.typ": tb-block',
            "",
            f"= {esc(cov['theme'])}",
            "",
        ]
        delivered = plan["delivered_by_req"].get(cov["req_id"]) or []
        chapter_pending: list[dict] = []
        seen_pending: set[str] = set()
        for block in delivered:
            lines.append(f'#tb-block("{block["qualified_id"]}")')
            lines.append(esc(block["text"]))
            lines.append("")
            for item in pending_by_block.get(block["qualified_id"], []):
                key = f"{item.get('capability_id')}/{item.get('key')}"
                if key not in seen_pending:
                    seen_pending.add(key)
                    chapter_pending.append(item)
        if chapter_pending:
            lines.append(f"== {esc('待核参数')}")
            lines.append("")
            lines.append(esc("以下参数在本次输入中缺失，不填书内示例值，取得对应依据后回填："))
            lines.append("")
            for item in chapter_pending:
                label = (
                    f"{item.get('label')}（{item.get('key')}）：影响块 {'、'.join(item.get('blocks') or [])}，"
                    f"所需依据类型为{item.get('needed_from') or item.get('source')}。"
                )
                lines.append("+ " + esc(label))
            lines.append("")
        files[f"chapters/{cov['_file']}"] = "\n".join(lines)

    # 缺口/冲突/待核总说明（生成说明，不冒充卡片正文；无已渲染章时保证工程可编译）。
    if plan["gaps"] or plan["conflicts"] or plan["pending"]:
        lines = [
            "// S31 缺口与待核说明（生成方汇总，非书籍卡片正文）。",
            '#import "../components.typ": *',
            '#import "../base.typ": tb-block',
            "",
            f"= {esc('缺口与待核说明')}",
            "",
        ]
        for gap in plan["gaps"]:
            if gap.get("req_id"):
                lines.append(
                    esc(
                        f"要求 {gap['req_id']}（{gap.get('theme', '')}）：{gap.get('reason', '')} "
                        f"需要：{'；'.join(gap.get('needed_materials') or [])}。建议：{gap.get('next_step', '')}。"
                    )
                )
                lines.append("")
        for conflict in plan["conflicts"]:
            lines.append(esc(f"冲突（{conflict.get('req_id', '')}）：{conflict.get('detail', '')}"))
            lines.append("")
        for item in plan["pending"]:
            lines.append(
                esc(
                    f"待核参数 {item.get('label')}（{item.get('key')}）：影响块 {'、'.join(item.get('blocks') or [])}，"
                    f"所需依据类型为{item.get('needed_from') or item.get('source')}。"
                )
            )
            lines.append("")
        files["chapters/99-gaps.typ"] = "\n".join(lines)
        main_lines.append('#include "chapters/99-gaps.typ"')
        main_lines.append("")

    files["main.typ"] = "\n".join(main_lines)
    files["README.md"] = (
        f"# 文字型工程（{tender['title']}，S31 书籍卡片调用）\n\n"
        "由 `distill.book_skill` 按招标要求选卡绑定生成；整份复制到仓库外后执行 `typst compile main.typ`。\n\n"
        f"- 要求 {plan['summary']['requirements']} 条：已响应 {plan['summary']['responded']}，"
        f"部分响应 {plan['summary']['partial']}，缺口 {plan['summary']['gap']}；"
        f"待核参数 {plan['summary']['pending_parameters']} 项，冲突 {plan['summary']['conflicts']} 项"
        "（见 internal/*.json）。\n"
        "- 缺尺寸节点图为原创示意，标注非施工详图；证据定位为离线/包内登记时见 internal/evidence.json。\n"
    )
    templates_dir = resource_root("templates") / "document"
    for name in ("base.typ", "components.typ"):
        path = templates_dir / name
        if not path.is_file():
            raise BookSkillError("template_missing", f"缺少文字型模板文件: {name}", {"file": name})
        files[name] = path.read_bytes()
    return files


def _visual_pages_and_assets(plan: dict) -> tuple[list[dict], dict[str, str]]:
    tender = plan["tender"]
    title = tender["title"] or "技术标"
    meta_parts = ["合成示例"] if tender.get("synthetic") else []
    if tender["date"]:
        meta_parts.append(tender["date"])
    pages: list[dict] = [
        {
            "page_id": "cover",
            "kind": "cover",
            "component": "tb-cover",
            "title": title,
            "kicker": "技术标",
            "subtitle": tender.get("subtitle") or "",
            "meta": " · ".join(meta_parts),
        },
        {"page_id": "toc", "kind": "toc", "component": "tb-toc-page", "title": "内容目录", "kicker": "目录"},
    ]
    assets: dict[str, str] = {}
    counter = 2
    for cov in plan["requirements"]:
        delivered = plan["delivered_by_req"].get(cov["req_id"]) or []
        req_norm = next(r for r in plan["request"]["requirements"] if r["req_id"] == cov["req_id"])
        slug = slugify(cov["req_id"])
        if not delivered:
            needed_parts: list[str] = []
            for gap in plan["gaps"]:
                if gap.get("req_id") == cov["req_id"]:
                    needed_parts.extend(gap.get("needed_materials") or [])
            if not needed_parts:
                needed_parts = ["补齐适用卡片与参数依据"]
            gap_items = [
                f"{cov['req_id']}（{cov['theme']}）：未形成可复用卡片正文，见内部缺口清单；需要："
                + "；".join(needed_parts)
            ]
            counter += 1
            pages.append(
                {
                    "page_id": f"{slug}-gap",
                    "kind": "checklist",
                    "component": "tb-checklist",
                    "title": cov["theme"],
                    "kicker": "缺口说明",
                    "items": gap_items,
                    "block_ids": [],
                    "module_id": "",
                    "note": "本页为缺口说明（非卡片正文）；补齐资料后重跑调用生成实质内容。",
                }
            )
            continue
        counter += 1
        pages.append(
            {
                "page_id": f"{slug}-section",
                "kind": "section",
                "component": "tb-section-divider",
                "title": cov["theme"],
                "kicker": "章节",
                "subtitle": f"对应要求：{cov['req_id']}",
            }
        )
        process_chunks = [delivered[i : i + 5] for i in range(0, len(delivered), 5)]
        for chunk_index, chunk in enumerate(process_chunks):
            counter += 1
            process_id = f"{slug}-process" if chunk_index == 0 else f"{slug}-process-{chunk_index + 1:02d}"
            pages.append(
                {
                    "page_id": process_id,
                    "kind": "process",
                    "component": "tb-process",
                    "title": f"{cov['theme']}工序拆解" if chunk_index == 0 else f"{cov['theme']}工序拆解（续）",
                    "kicker": "工序拆解",
                    "steps": [_step_label(b["text"]) for b in chunk],
                    "block_ids": [b["qualified_id"] for b in chunk],
                    "module_id": chunk[0]["capability_id"] if chunk else "",
                    "note": "步骤标签由同一绑定正文提取；完整正文见检查清单页（不重写）。",
                }
            )
        # 原创节点示意大图页（同块 ID，缺尺寸标注非施工详图）。
        asset_name = f"assets/{slug}-node-schematic.svg"
        assets[asset_name] = build_node_schematic_svg(req_norm, delivered)
        # 图题保持可同页（完整块/证据映射在 internal/evidence.json，块号亦见页首注释）。
        caption = (
            f"图 {cov['req_id']}　原创节点示意（非施工详图，尺寸待图纸核定）；"
            f"共 {len(delivered)} 块，块号与证据页见内部证据表；离线定位未回看原页。"
        )
        counter += 1
        pages.append(
            {
                "page_id": f"{slug}-schematic",
                "kind": "bigimage",
                "component": "tb-bigimage",
                "title": "节点示意（非施工详图）",
                "kicker": "原创示意",
                "asset": asset_name,
                "caption": caption,
                "figure_id": f"FIG-{slug.upper()}",
                "block_ids": [b["qualified_id"] for b in delivered],
            }
        )
        chunks = [delivered[i : i + _VISUAL_ITEMS_PER_PAGE] for i in range(0, len(delivered), _VISUAL_ITEMS_PER_PAGE)]
        for chunk_index, chunk in enumerate(chunks):
            counter += 1
            page_id = f"{slug}-checklist-{chunk_index + 1:02d}" if chunk_index else f"{slug}-checklist"
            pages.append(
                {
                    "page_id": page_id,
                    "kind": "checklist",
                    "component": "tb-checklist",
                    "title": cov["theme"] if chunk_index == 0 else f"{cov['theme']}（续）",
                    "kicker": "检查清单",
                    "items": [b["text"] for b in chunk],
                    "block_ids": [b["qualified_id"] for b in chunk],
                    "module_id": chunk[0]["capability_id"] if chunk else "",
                    "note": "条目为与文字型同一绑定正文（不重写）；图例见节点示意页。",
                }
            )
    for index, page in enumerate(pages, 1):
        page["file"] = f"{index:02d}-{slugify(page['page_id'])}.typ"
        page["expected_pdf_page"] = index
    toc = next(p for p in pages if p["kind"] == "toc")
    toc["toc_entries"] = [(str(p["title"]), str(p["page_id"])) for p in pages if p["kind"] != "toc"]
    return pages, assets


def _render_visual_files(plan: dict) -> tuple[dict[str, str | bytes], list[dict]]:
    pages, assets = _visual_pages_and_assets(plan)
    plan["_visual_pages"] = pages
    files: dict[str, str | bytes] = {
        "main.typ": render_main_typ(pages),
        "README.md": (
            f"# 图册型工程（{plan['tender']['title']}，S31 书籍卡片调用）\n\n"
            "由 `distill.book_skill` 与文字型共用同一选材与绑定正文生成；整份复制到仓库外后执行 `typst compile main.typ`。\n"
            "- 节点图为原创示意（非施工详图）；证据定位/离线状态见图注与 internal/evidence.json。\n"
        ),
    }
    for page in pages:
        page_text = render_page_typ(page)
        if page.get("block_ids"):
            first_nl = page_text.find("\n")
            marker = f"// 内容块：{'、'.join(page['block_ids'])}\n"
            page_text = page_text[: first_nl + 1] + marker + page_text[first_nl + 1 :] if first_nl >= 0 else marker + page_text
        files[f"pages/{page['file']}"] = page_text
    for rel, content in assets.items():
        files[rel] = content
    templates_dir = resource_root("templates") / "visual"
    template_files = {
        "base.typ": templates_dir / "base.typ",
        "layouts.typ": templates_dir / "layouts.typ",
        "theme.typ": templates_dir / "themes" / "engineering.typ",
    }
    for name, path in template_files.items():
        if not path.is_file():
            raise BookSkillError("template_missing", f"缺少图册模板文件: {name}", {"file": name})
        files[name] = path.read_bytes()
    return files, pages


def _write_files(root: Path, files: dict[str, str | bytes]) -> None:
    for relative, content in sorted(files.items()):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="\n")


def _public_coverage(plan: dict) -> dict:
    requirements = []
    for cov in plan["requirements"]:
        entry = {k: copy.deepcopy(v) for k, v in cov.items() if not k.startswith("_")}
        requirements.append(entry)
    return {
        "format": "tenderblueprint-book-skill-coverage",
        "format_version": "1.0",
        "mode": plan["mode"],
        "modes": list(plan["modes"]),
        "title": plan["tender"]["title"],
        "bid_mode": plan["tender"]["bid_mode"],
        "evidence_online": bool(plan["evidence_online"]),
        "revoked_sources": list(plan["revoked_sources"]),
        "source": copy.deepcopy(plan["source_info"]),
        "complete": bool(plan["complete"]),
        "blocked": bool(plan["blocked"]),
        "summary": copy.deepcopy(plan["summary"]),
        "page_basis": "expected_visual_page_order_not_compiled",
        "requirements": requirements,
    }


def write_book_skill_project(
    plan: dict,
    out_dir: Path | str,
    *,
    compile_pdf: bool = False,
) -> dict:
    """写出双模式工程与内部表；``compile_pdf`` 时仓内编译并回填实际页码。"""
    root = Path(out_dir).expanduser().resolve()
    mode = plan["mode"]
    source_root = root / "source"
    visual_pages: list[dict] = []
    if "document" in plan["modes"]:
        doc_files = _render_document_files(plan)
        doc_root = source_root / "document" if mode == "both" else source_root
        _write_files(doc_root, doc_files)
    if "visual" in plan["modes"]:
        vis_files, visual_pages = _render_visual_files(plan)
        vis_root = source_root / "visual" if mode == "both" else source_root
        _write_files(vis_root, vis_files)

    coverage = _public_coverage(plan)
    if visual_pages:
        coverage["summary"]["expected_visual_pages"] = len(visual_pages)
        # 图册预期页回填到要求级（编译后由 backfill 覆盖为实际页）。
        by_block: dict[str, int] = {}
        for page in visual_pages:
            for qualified in page.get("block_ids") or []:
                by_block.setdefault(str(qualified), int(page["expected_pdf_page"]))
        for cov in coverage["requirements"]:
            found = sorted({by_block[b["qualified_id"]] for b in cov.get("blocks") or [] if b["qualified_id"] in by_block})
            cov.setdefault("pages", {})["visual_expected"] = found

    internal = root / "internal"
    internal.mkdir(parents=True, exist_ok=True)
    pending_doc = {
        "format": "tenderblueprint-book-skill-pending",
        "format_version": "1.0",
        "count": len(plan["pending"]),
        "parameters": [
            {
                "key": item.get("key"),
                "label": item.get("label"),
                "type": item.get("type"),
                "unit": item.get("unit") or "",
                "source": item.get("source"),
                "needed_from": item.get("needed_from") or item.get("source"),
                "missing": item.get("missing"),
                "capability_id": item.get("capability_id"),
                "blocks": list(item.get("blocks") or []),
                "affected_req_ids": list(item.get("affected_req_ids") or []),
                **({"reason": item["reason"]} if item.get("reason") else {}),
            }
            for item in plan["pending"]
        ],
    }
    gaps_doc = {
        "format": "tenderblueprint-book-skill-gaps",
        "format_version": "1.0",
        "count": len(plan["gaps"]),
        "mandatory_gap_req_ids": list(plan["summary"]["mandatory_gap_req_ids"]),
        "gaps": copy.deepcopy(plan["gaps"]),
    }
    conflicts_doc = {
        "format": "tenderblueprint-book-skill-conflicts",
        "format_version": "1.0",
        "count": len(plan["conflicts"]),
        "conflicts": copy.deepcopy(plan["conflicts"]),
    }
    evidence_doc = {
        "format": "tenderblueprint-book-skill-evidence",
        "format_version": "1.0",
        "evidence_online": bool(plan["evidence_online"]),
        "revoked_sources": list(plan["revoked_sources"]),
        "note": "定位来自卡片/包内登记；来源离线/撤销时 availability=offline，未回看原页，不冒充回看成功。",
        "mappings": copy.deepcopy(plan["evidence"]),
    }

    coverage_path = internal / "coverage.json"
    coverage_path.write_text(json.dumps(coverage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (internal / "pending.json").write_text(json.dumps(pending_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (internal / "gaps.json").write_text(json.dumps(gaps_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (internal / "conflicts.json").write_text(json.dumps(conflicts_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (internal / "evidence.json").write_text(json.dumps(evidence_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    if compile_pdf:
        coverage = compile_and_backfill(root)

    return {
        "ok": True,
        "out_dir": str(root),
        "source_dir": str(source_root),
        "mode": mode,
        "modes": list(plan["modes"]),
        "complete": bool(plan["complete"]),
        "blocked": bool(plan["blocked"]),
        "summary": copy.deepcopy(plan["summary"]),
        "coverage": coverage,
        "bound_blocks": dict(plan["bound_blocks"]),
        "visual_pages": [
            {
                "page_id": p["page_id"],
                "title": p["title"],
                "kind": p["kind"],
                "file": p["file"],
                "expected_pdf_page": p["expected_pdf_page"],
                "block_ids": list(p.get("block_ids") or []),
            }
            for p in visual_pages
        ],
    }


def compile_and_backfill(out_dir: Path | str) -> dict:
    """编译已写工程并以 PDF 文本片段回填块实际页码（无 typst 显式报错）。"""
    from .compose import compile_project, index_pdf_text

    root = Path(out_dir).expanduser().resolve()
    coverage_path = root / "internal" / "coverage.json"
    if not coverage_path.is_file():
        raise BookSkillError("coverage_missing", "缺少 internal/coverage.json，无法回填页码", {"path": str(coverage_path)})
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    modes = list(coverage.get("modes") or [])
    snippets: dict[str, str] = {}
    for req in coverage.get("requirements") or []:
        for block in req.get("blocks") or []:
            if block.get("qualified_id") and block.get("snippet") and block["qualified_id"] not in snippets:
                snippets[block["qualified_id"]] = block["snippet"]
    page_counts: dict[str, int] = {}
    pages_by_mode: dict[str, dict[str, list[int]]] = {}
    for mode in modes:
        if len(modes) == 1:
            project_dir = root / "source" if not (root / "source" / mode).is_dir() else root / "source" / mode
            if not (project_dir / "main.typ").is_file():
                project_dir = root / "source" / mode
        else:
            project_dir = root / "source" / mode
        try:
            pdf_path = compile_project(project_dir)
        except Exception as exc:
            raise BookSkillError(getattr(exc, "code", "compile_failed"), str(exc), getattr(exc, "details", {})) from exc
        try:
            from pypdf import PdfReader

            page_counts[mode] = len(PdfReader(str(pdf_path)).pages)
        except Exception:
            page_counts[mode] = 0
        pages_by_mode[mode] = index_pdf_text(pdf_path, snippets)
    for mode, block_pages in pages_by_mode.items():
        for req in coverage.get("requirements") or []:
            found: set[int] = set()
            for block in req.get("blocks") or []:
                found.update(block_pages.get(block.get("qualified_id") or "", []))
            req.setdefault("pages", {})[mode] = sorted(found)
    coverage["page_basis"] = "compiled_pdf_backfill"
    coverage.setdefault("summary", {})["page_counts"] = page_counts
    coverage_path.write_text(json.dumps(coverage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return coverage


def build_book_skill(request, cards=None, out_dir: Path | str = ".", **kwargs) -> dict:
    """便捷入口：规划并写出（``plan_book_skill`` + ``write_book_skill_project``）。"""
    plan = plan_book_skill(request, cards, **{k: v for k, v in kwargs.items() if k in (
        "source", "expected_kind", "project_facts", "evidence_online", "revoked_sources", "base_dir")})
    return write_book_skill_project(plan, out_dir, compile_pdf=bool(kwargs.get("compile_pdf", False)))


# ---------------------------------------------------------------------------
# 私有包构建与回退（S25a 之上的卡片入包）
# ---------------------------------------------------------------------------


def _asset_safe_name(name: str) -> str | None:
    raw = str(name or "")
    if not raw or "\\" in raw or raw.startswith("/") or ":" in raw:
        return None
    parts = PurePosixPath(raw).parts
    if not parts or any(p in ("..", "") for p in parts):
        return None
    return "/".join(parts)


def build_book_package(
    cards: list[dict],
    library_dir: Path | str,
    version: str,
    *,
    package_kind: str = "private",
    assets: dict[str, bytes] | None = None,
    parent: str | None = None,
) -> dict:
    """把已审核可复用卡片建成 S25a 自足包（模块承载正文，资产白名单+哈希）。

    未达 ``reusable`` 的卡片不入包（逐项记 ``skipped``）；变量只保留正文
    实际引用者（悬空参数不入包，并记入报告）；卡片部位写入模块主题以
    便包后定位；证据页/区域/版次写入块定位供包后重构。公开合成包
    携带资产直接拒绝。
    """
    from .book_cards import card_to_module

    if package_kind not in ("private", "public_synthetic"):
        raise BookSkillError("package_kind_invalid", f"未知 package_kind: {package_kind!r}", {"package_kind": package_kind})
    asset_items: dict[str, bytes] = {}
    for name, data in (assets or {}).items():
        safe = _asset_safe_name(str(name).removeprefix("assets/"))
        if safe is None:
            raise BookSkillError("asset_path_unsafe", f"资产路径不安全: {name!r}", {"asset": str(name)})
        suffix = Path(safe).suffix.lower()
        if suffix not in ALLOWED_ASSET_SUFFIXES:
            raise BookSkillError(
                "asset_not_whitelisted",
                f"资产 {safe} 后缀 {suffix!r} 不在白名单内，拒绝入包",
                {"asset": safe, "suffix": suffix},
            )
        asset_items[f"assets/{safe}"] = bytes(data)
    if package_kind == "public_synthetic" and asset_items:
        raise BookSkillError(
            "public_asset_forbidden",
            "公开合成包拒绝随包资产（只发布文本卡片）；如需资产请改发私有包",
            {"assets": sorted(asset_items)},
        )

    modules: list[dict] = []
    texts_by_module: dict[str, dict[str, str]] = {}
    skipped: list[dict] = []
    dropped_params: list[dict] = []
    _check_unique_cards(cards or [])
    for card in cards or []:
        cap = str(card.get("capability_id") or "")
        if not cap:
            skipped.append({"capability_id": "", "reason": "缺少 capability_id"})
            continue
        if card.get("status") != "reusable":
            skipped.append({"capability_id": cap, "reason": f"状态 {card.get('status')} 非 reusable，不入包"})
            continue
        blockers = reusable_blockers(card)
        if blockers:
            raise BookSkillError("card_not_reusable", f"卡片 {cap} 复核失败，拒绝入包", {"blockers": blockers})
        texts = {
            str(b.get("id")): str(b.get("text") or "")
            for b in (card.get("body_blocks") or [])
            if isinstance(b, dict) and str(b.get("id") or "")
        }
        if not texts:
            skipped.append({"capability_id": cap, "reason": "正文块为空，不入包"})
            continue
        referenced = set()
        for text in texts.values():
            referenced.update(find_parameters(text))
        try:
            module = card_to_module(card)
        except Exception as exc:
            raise BookSkillError("module_invalid", f"卡片 {cap} 转模块失败: {exc}", {"capability_id": cap}) from exc
        kept_params = []
        for param in module.get("parameters") or []:
            if param.get("key") in referenced:
                kept_params.append(param)
            else:
                dropped_params.append({"capability_id": cap, "key": param.get("key"), "reason": "正文未引用，悬空参数不入包"})
        module["parameters"] = kept_params
        location = str(card.get("location") or "")
        topics = [str(t) for t in (module.get("topics") or [])]
        if location and location not in topics:
            topics.append(location)
        module["topics"] = topics
        # 证据页/区域/版次写入块定位（模块 locator 为自由字典，包后可重构）。
        locators = {
            ev["block_id"]: {
                "page": ev["page_no"],
                "block_id": ev["block_id"],
                "region": copy.deepcopy(ev["region"]),
                "edition": ev["edition"],
                "figure_ref": ev.get("figure_ref") or "",
            }
            for ev in card["evidence"]
        }
        referenced_evidence: set[str] = set()
        for block in module.get("blocks") or []:
            for src in block.get("sources") or []:
                ref = src["locator"]["block_id"]
                src["locator"] = locators[ref]
                referenced_evidence.add(ref)
            first_sources = block.get("sources") or []
            if first_sources:
                block["locator"] = copy.deepcopy(first_sources[0].get("locator") or {})
        # 卡片级补充图证同样参与冲突与撤销，但不冒充首段正文的直接来源。
        supplemental = [
            {"source_id": ev["source_id"], "locator": locators[ev["block_id"]]}
            for ev in card["evidence"] if ev["block_id"] not in referenced_evidence
        ]
        if supplemental:
            module["blocks"][0]["locator"]["supplemental_evidence"] = supplemental
        try:
            pending_mod = transition_module(module, "pending", reason="书籍卡片入包（S31）")
            reusable_mod = transition_module(pending_mod, "reusable", reason="书籍卡片入包（S31）", block_texts=texts)
        except ModuleDistillError as exc:
            raise BookSkillError(
                exc.code,
                f"卡片 {cap} 未达到模块 reusable 入包闸门: {exc}",
                {"capability_id": cap, **(exc.details or {})},
            ) from exc
        modules.append(reusable_mod)
        texts_by_module[cap] = texts
    if not modules:
        raise BookSkillError("no_reusable_cards", "无可入包的 reusable 卡片，拒绝建空包", {"skipped": skipped})

    tmp_root = Path(tempfile.mkdtemp(prefix="tenderblueprint-book-ws-"))
    try:
        workspace = tmp_root / "workspace"
        # R2.2.7：provenance 仅收录实际入包卡片的 source_id
        # （cards 全集含未入包卡片，会误报来源）。
        _packaged_caps = set(texts_by_module)
        source_ids = sorted(
            {str(ev.get("source_id")) for card in (cards or []) if str(card.get("capability_id") or "") in _packaged_caps for ev in (card.get("evidence") or []) if ev.get("source_id")}
        )
        write_module_workspace(
            modules,
            texts_by_module,
            workspace,
            provenance={
                "synthetic": package_kind == "public_synthetic",
                "sources": [{"source_id": sid} for sid in source_ids],
            },
        )
        if asset_items:
            for rel, data in sorted(asset_items.items()):
                target = workspace / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        # R2.2.7：资产校验前移至 build_release 之前——先做工作区资产
        # 白名单预检（validate_release 须 manifest，工作区尚无；
        # 发布后仍走 validate_book_assets 全量校验），未通过时拒绝
        # 建版发布，避免已发布半成品版。
        _pre_errors: list[dict] = []
        if package_kind == "public_synthetic" and asset_items:
            _pre_errors.append(
                {"code": "public_asset_forbidden", "path": "assets/",
                 "detail": "公开合成包拒绝随包资产（只发布文本卡片）"}
            )
        for _rel in sorted(asset_items):
            _suffix = Path(_rel).suffix.lower()
            if _suffix not in ALLOWED_ASSET_SUFFIXES:
                _pre_errors.append(
                    {"code": "asset_not_whitelisted", "path": _rel,
                     "detail": f"资产后缀 {_suffix!r} 不在白名单内"}
                )
        if _pre_errors:
            raise BookSkillError(
                "package_validation_failed",
                "待入包资产校验未通过，拒绝建版（见 errors）",
                {"errors": _pre_errors},
            )
        try:
            built = build_release(workspace, library_dir, version, parent=parent, package_kind=package_kind)
        except PackageError as exc:
            raise BookSkillError(exc.code, str(exc), exc.details) from exc
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    release_dir = Path(built["release_dir"])
    assets_report = validate_book_assets(release_dir, package_kind)
    if not assets_report["ok"]:
        raise BookSkillError(
            "package_validation_failed",
            "发布版资产/哈希校验未通过（见 errors）",
            {"errors": assets_report["errors"]},
        )
    return {
        "ok": True,
        "package_version": version,
        "package_kind": package_kind,
        "release_dir": str(release_dir),
        "module_ids": sorted(texts_by_module),
        "skipped": skipped,
        "dropped_params": dropped_params,
        "asset_count": len(asset_items),
        "assets_report": assets_report,
        "built": built,
    }


def rollback_book_package(library_dir: Path | str, target_version: str) -> dict:
    """回退私有包当前指针到目标版本（复用 S25a，校验后生效）。"""
    try:
        report = rollback_release(library_dir, target_version)
    except PackageError as exc:
        raise BookSkillError(exc.code, str(exc), exc.details) from exc
    release_dir = Path(library_dir) / "releases" / target_version
    assets_report = validate_book_assets(release_dir) if release_dir.is_dir() else None
    return {"rollback": report, "assets_report": assets_report}


def sha256_hex(data: bytes) -> str:
    """资产哈希小工具（与包内 manifest 同口径，供调用方登记/比对）。"""
    return hashlib.sha256(data).hexdigest()


__all__ = [
    "ALLOWED_ASSET_SUFFIXES",
    "MODES",
    "BookSkillError",
    "build_book_package",
    "build_book_skill",
    "build_node_schematic_svg",
    "card_applies",
    "compile_and_backfill",
    "expand_conditions",
    "load_cards_from_source",
    "normalize_book_requirement",
    "plan_book_skill",
    "rollback_book_package",
    "select_cards_for_requirement",
    "sha256_hex",
    "validate_book_assets",
    "write_book_skill_project",
]
