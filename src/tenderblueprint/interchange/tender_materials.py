"""S104 材料组装、固定格式件校验与 Office 交付预检（自研实现）。

行为口径（参考 Hugin B 模式材料组装契约与 joychin 格式件只拷不改纪律，
不复制其模板与脚本）：

- 材料组装按主体（``subject_id``/``enterprise_id``）、类型
  （``material_type``/``cert_name``）与有效期，在本次招标基准日匹配槽位；
  跨企业/跨主体候选进 ``rejected_candidates`` 逐项说明，绝不计命中；
  过期、有效期缺失/非法、长期有效无依据均不计合格（复用
  ``requirements/personnel`` 的证书状态语义）；缺件进 ``pending``，
  不编造。主体未登记的索引条目作 ``subject_unknown``，不默认归本企业。
- 固定格式件只比对不修改：校验文件哈希与受保护字段（core/custom
  元数据与正文关键文本），报告逐项结果；原件字节在校验前后不变。
- Office 交付预检扫描 DOCX/PPTX 的元数据（core/app/custom）、全部
  ``.rels`` 外链与绝对路径目标（含根绝对与包逃逸）、已知 XML 部件
  （正文/页眉页脚/批注/备注/脚注尾注/图表/customXml/修订作者属性）
  中的身份术语泄漏，给报告不静默改原件。暗标下泄漏为 error 阻断；
  亮标降为 warning 仅报告。未知部件与二进制部件（图片/缩略图）不
  静默放行，记 ``unknowns`` 并置 ``complete=false``。索引标不可读或
  无哈希的材料不计命中。DOCX/PPTX 只作预检与参考，不进入 Typst
  主链，文字型 A4 与图文 16:9 两条 Typst 原生输出保持不变。

扫描口径声明（复核书面待核，已确认）：

- 关系目标以反斜杠开头者（如 ``\\server\\share`` 以外的单反斜杠
  ``\\etc`` 形态）：OPC 规范以正斜杠为包内分隔，反斜杠开头不属于
  合法包内相对引用，本扫描按绝对/逃逸目标从严拦截（盘符与 UNC
  另由 ``absolute_target`` 分支覆盖）。若上游生成器合法使用反斜杠
  相对引用，须改用正斜杠后重跑，不得放行。
- 含媒体图片的交付件（ppt/media、word/media 等二进制部件非空）
  恒为 ``incomplete``（``complete=false``、``ok=false``）：图片文字
  机器不扫，只能靠逐页视觉审核闭合。联测按此对接，不得把含图件
  的 incomplete 当作误报放行；自动通过仅限无二进制部件件。
- 哈希闸约束：无哈希不计命中仅对文件型索引材料（``source_ref`` 以
  ``reflib:`` 前缀登记，如 ``materials_from_reflib_index``）生效。
  人员证书等非文件型登记（``persons.json`` 来源）本体不在包文件内，
  不设哈希闸。后续若有新适配器引入文件型材料，须同步把其
  ``source_ref`` 前缀纳入哈希闸判定，否则空哈希可绕过。

纯标准库实现（zipfile + xml.etree），不依赖 python-docx/python-pptx，
不联网、不 OCR、不写原件。已有 ``interchange`` 导出面
（``docx_native``/``pptx_native``/``visual_pptx``）不改动。
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

__all__ = [
    "MaterialError",
    "assemble_materials",
    "normalize_material",
    "materials_from_reflib_index",
    "materials_from_persons",
    "materials_from_sources",
    "verify_fixed_form",
    "precheck_office_file",
    "precheck_office_files",
    "sha256_file",
    "cert_validity_status",
]

LONG_TERM_EXPIRY_VALUES = frozenset({"长期有效", "长期", "永久"})

# Office 包内元数据 part 名（docx/pptx 同之）
CORE_PROPS_PART = "docProps/core.xml"
APP_PROPS_PART = "docProps/app.xml"
CUSTOM_PROPS_PART = "docProps/custom.xml"
# 关系 part 与超链接类型
_RELS_SUFFIX = ".rels"
_HYPERLINK_RELTYPE_SUFFIX = "/hyperlink"
_EXTERNAL_TARGET_MODES = ("External",)
_ABSOLUTE_TARGET_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")
_URL_TARGET_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class MaterialError(RuntimeError):
    """材料接口错误，``code`` 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    target = Path(path)
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_date(value) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value).strip().replace("/", "-"))
    except (ValueError, TypeError):
        return None


def cert_validity_status(material: dict, base: date) -> str:
    """证书有效性状态，复用人员证书语义：valid/expired/unknown/invalid_date。

    有效期缺失、非法日期均不计合格；长期有效须有 ``validity_basis``。
    """
    expiry_raw = material.get("expiry")
    if isinstance(expiry_raw, str) and expiry_raw.strip() in LONG_TERM_EXPIRY_VALUES:
        basis = material.get("validity_basis")
        if isinstance(basis, str) and basis.strip():
            return "valid"
        return "unknown"
    if expiry_raw is None or (isinstance(expiry_raw, str) and not expiry_raw.strip()):
        return "unknown"
    expiry = _parse_date(expiry_raw)
    if expiry is None:
        return "invalid_date"
    if expiry < base:
        return "expired"
    return "valid"


def _first(d: dict, *keys, default=None):
    for key in keys:
        if isinstance(d, dict) and d.get(key) is not None:
            return d[key]
    return default


def _norm_str(value) -> str:
    return str(value).strip() if value is not None else ""


def _norm_type(value) -> str:
    return re.sub(r"\s+", "", _norm_str(value).lower())


def _cert_name_match(required: str, candidate: str) -> bool:
    """证书名匹配口径：精确相等（归一化空白/大小写后）。

    不使用子串包含：如槽位要「一级建造师」不得命中「二级建造师」或
    「一级建造师（建筑工程）」之外的类别名混淆件。登记写法与槽位要求
    不完全一致时作 ``type_mismatch`` 拒绝，由登记方改准后重跑。
    """
    return _norm_type(required) == _norm_type(candidate) and bool(_norm_type(required))


# ---------------------------------------------------------------------------
# 材料规范化与既有索引适配
# ---------------------------------------------------------------------------


def normalize_material(material: dict) -> dict:
    """把任意来源的材料登记归一为组装口径（缺失主体不猜测、保持空）。"""
    if not isinstance(material, dict):
        raise MaterialError("material_invalid", f"材料须为对象: {material!r}", {})
    cert = material.get("certificate") if isinstance(material.get("certificate"), dict) else {}
    merged = {**material, **{k: v for k, v in cert.items() if k not in material}}
    evidence_registered = merged.get("evidence_registered")
    out = {
        "material_id": _norm_str(_first(merged, "material_id", "id", "sample_id", "source_id")),
        "subject_id": _norm_str(_first(merged, "subject_id", "subject", "owner_id")),
        "enterprise_id": _norm_str(_first(merged, "enterprise_id", "enterprise", "company_id", "owner")),
        "holder_name": _norm_str(_first(merged, "holder_name", "holder", "issued_to")),
        "material_type": _norm_str(_first(merged, "material_type", "type", "kind")),
        "cert_name": _norm_str(_first(merged, "cert_name", "certificate_name", "name")),
        "name": _norm_str(_first(merged, "name", "title")),
        "path": _norm_str(_first(merged, "path", "file_path", "rel_path")),
        "sha256": _norm_str(_first(merged, "sha256", "hash")).lower(),
        "expiry": _first(merged, "expiry", default=""),
        "validity_basis": _norm_str(_first(merged, "validity_basis")),
        "review_status": _norm_str(_first(merged, "review_status", "status")),
        "readable": bool(_first(merged, "readable", default=True)),
        "evidence_id": _norm_str(_first(merged, "evidence_id")),
        "source_ref": _norm_str(_first(merged, "source_ref", "ref")),
    }
    if evidence_registered is not None:
        out["evidence_registered"] = bool(evidence_registered)
    return out


def materials_from_reflib_index(index: dict) -> list[dict]:
    """从 ``reflib.indexer.load_index`` 的私有索引适配材料登记。

    只读消费索引条目；条目本身不含企业归属字段时主体保持“未登记”，
    组装阶段作 ``subject_unknown`` 处理，禁止默认当成本企业材料。
    本适配器以 ``reflib:`` 前缀登记 ``source_ref``，组装时无哈希者
    （``sha256`` 为空）判 ``hash_missing`` 不计命中；新增文件型适配器
    须同步把其前缀纳入哈希闸（见模块头约束）。
    """
    if not isinstance(index, dict):
        raise MaterialError("index_invalid", "资料索引须为对象", {})
    out = []
    for entry in index.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        out.append(
            normalize_material(
                {
                    "material_id": entry.get("sample_id"),
                    "subject_id": entry.get("subject_id"),
                    "enterprise_id": entry.get("enterprise_id"),
                    "holder_name": entry.get("holder_name"),
                    "material_type": entry.get("category_hint") or entry.get("file_type"),
                    "name": entry.get("file_name") or entry.get("rel_path"),
                    "path": entry.get("path_abs") or entry.get("rel_path"),
                    "sha256": entry.get("sha256"),
                    "readable": entry.get("readable_status") == "readable",
                    "source_ref": f"reflib:{entry.get('sample_id')}",
                }
            )
        )
    return out


def materials_from_persons(persons: list, evidence_by_id: dict | None = None) -> list[dict]:
    """从 ``data/persons.json`` 人员及其证书登记适配材料。

    主体以人员所属企业（``enterprise_id``/``company_id``）登记；证书
    证据未登记时在组装阶段不计合格（见 ``assemble_materials``）。
    """
    ev_by_id = evidence_by_id or {}
    out = []
    for person in persons or []:
        if not isinstance(person, dict):
            continue
        subject = _norm_str(_first(person, "person_id", "id"))
        enterprise = _norm_str(_first(person, "enterprise_id", "company_id", "enterprise"))
        for cert in person.get("certificates") or []:
            if not isinstance(cert, dict):
                continue
            ev_id = _norm_str(cert.get("evidence_id"))
            evidence_registered = bool(ev_id and ev_id in ev_by_id)
            out.append(
                normalize_material(
                    {
                        "material_id": f"{subject}:{cert.get('name')}:{cert.get('number')}",
                        "subject_id": subject,
                        "enterprise_id": enterprise,
                        "holder_name": person.get("name"),
                        "material_type": "certificate",
                        "cert_name": cert.get("name"),
                        "name": cert.get("name"),
                        "expiry": cert.get("expiry"),
                        "validity_basis": cert.get("validity_basis"),
                        "evidence_id": ev_id,
                        "evidence_registered": evidence_registered,
                        "review_status": (ev_by_id.get(ev_id) or {}).get("review_status")
                        if evidence_registered
                        else "",
                        "source_ref": "persons.json",
                    }
                )
            )
    return out


def materials_from_sources(sources: list) -> list[dict]:
    """从 ``data/sources.json``（Source 登记）适配材料，哈希以登记为准。"""
    out = []
    for source in sources or []:
        if not isinstance(source, dict):
            continue
        out.append(
            normalize_material(
                {
                    "material_id": source.get("source_id"),
                    "subject_id": source.get("subject_id"),
                    "enterprise_id": source.get("enterprise_id"),
                    "material_type": source.get("type"),
                    "name": source.get("source_id"),
                    "path": source.get("path"),
                    "sha256": source.get("sha256"),
                    "review_status": source.get("status"),
                    "source_ref": f"source:{source.get('source_id')}",
                }
            )
        )
    return out


# ---------------------------------------------------------------------------
# 材料组装：主体 × 类型 × 有效期；缺件 pending；禁止串企业
# ---------------------------------------------------------------------------


def _slot_subject(slot: dict, request_subject: dict) -> tuple[str, str]:
    return (
        _norm_str(_first(slot, "subject_id", default=request_subject.get("subject_id", ""))),
        _norm_str(_first(slot, "enterprise_id", default=request_subject.get("enterprise_id", ""))),
    )


def assemble_materials(request: dict, materials: list[dict]) -> dict:
    """按槽位组装材料并给出完整报告（纯计算，不写文件、不读原件）。

    ``request`` 键：``subject``{subject_id, enterprise_id, name}、
    ``base_date``（ISO，必填）、``bid_mode``（bright/anonymous）、
    ``slots``[{slot_id, material_type, subject_id?, enterprise_id?,
    cert_name?, require_validity?, required?}]、
    ``fixed_forms``[{form_id, path, expected_sha256, protected_core_properties?,
    protected_custom_properties?, protected_text?}]、
    ``office_files``[路径|{path}]、``identity_terms``[str|{term}]。

    判定顺序（逐槽位）：主体不符 → ``cross_subject`` 拒绝；主体未登记 →
    ``subject_unknown`` 拒绝；类型/证书名不符 → ``type_mismatch`` 拒绝；
    要求有效期且证书过期 → ``expired``；有效期缺失/长期无依据 →
    ``unknown_validity``，非法日期 → ``invalid_date``（与
    ``personnel._cert_status`` 四态分码一致）；证书证据未登记 →
    ``evidence_missing``。
    同槽位有合格候选取登记序第一个，其余合格者记 ``alternatives``。
    必填槽位缺件使报告 ``complete=false`` 且 ``blocked=true``。
    """
    if not isinstance(request, dict):
        raise MaterialError("request_invalid", "组装请求须为对象", {})
    base_date_raw = _first(request, "base_date", "baseDate")
    base = _parse_date(base_date_raw)
    if base is None:
        raise MaterialError(
            "base_date_invalid", f"基准日期无效或缺失: {base_date_raw!r}（须 ISO 日期）", {}
        )
    subject_req = request.get("subject") if isinstance(request.get("subject"), dict) else {}
    req_subject_id = _norm_str(subject_req.get("subject_id"))
    req_enterprise_id = _norm_str(subject_req.get("enterprise_id"))
    if not req_subject_id and not req_enterprise_id:
        raise MaterialError(
            "subject_missing",
            "组装请求缺少主体（subject.subject_id 或 subject.enterprise_id），拒绝默认企业",
            {},
        )
    bid_mode = _norm_str(_first(request, "bid_mode", default="bright")).lower() or "bright"
    if bid_mode not in ("bright", "anonymous", "明标", "暗标"):
        raise MaterialError("bid_mode_invalid", f"未知明暗标 bid_mode: {bid_mode!r}", {})
    bid_mode = "anonymous" if bid_mode in ("anonymous", "暗标") else "bright"

    slots_raw = request.get("slots")
    if not isinstance(slots_raw, list) or not slots_raw:
        raise MaterialError("slots_missing", "组装请求缺少 slots（须为非空列表）", {})
    normalized = [normalize_material(m) for m in materials or []]

    entries: list[dict] = []
    matched: list[dict] = []
    pending: list[dict] = []
    rejected: list[dict] = []
    seen_slot_ids: set[str] = set()

    for slot in slots_raw:
        if not isinstance(slot, dict):
            raise MaterialError("slot_invalid", f"槽位须为对象: {slot!r}", {})
        slot_id = _norm_str(_first(slot, "slot_id", "id"))
        if not slot_id:
            raise MaterialError("slot_invalid", "槽位缺少 slot_id", {"slot": slot})
        if slot_id in seen_slot_ids:
            raise MaterialError("slot_invalid", f"槽位 slot_id 重复: {slot_id}", {"slot_id": slot_id})
        seen_slot_ids.add(slot_id)
        slot_subject_id, slot_enterprise_id = _slot_subject(
            slot, {"subject_id": req_subject_id, "enterprise_id": req_enterprise_id}
        )
        slot_type = _norm_str(_first(slot, "material_type", "type"))
        slot_cert = _norm_str(_first(slot, "cert_name", "certificate_name"))
        require_validity = bool(_first(slot, "require_validity", default=True))
        required = _first(slot, "required", default=True)
        required = bool(required)

        qualified: list[dict] = []
        for cand in normalized:
            # 可读与哈希闸：索引标不可读、或无文件哈希的材料不计命中
            # （reflib 占位/损坏件 sha256 为空，必须显式挡在门外）。
            if cand.get("readable") is False:
                rejected.append(_reject(slot_id, cand, "not_readable",
                                        f"材料 {cand.get('material_id')} 在索引中不可读（占位/损坏/未解析），不计命中"))
                continue
            if _norm_str(cand.get("sha256")) == "" and cand.get("source_ref", "").startswith("reflib:"):
                rejected.append(_reject(slot_id, cand, "hash_missing",
                                        f"材料 {cand.get('material_id')} 无文件哈希（索引未登记），不能确认本体，不计命中"))
                continue
            # 主体闸：先判归属，再判类型与有效期（跨企业材料不以任何理由命中）。
            cand_subject = cand.get("subject_id") or ""
            cand_enterprise = cand.get("enterprise_id") or ""
            if not cand_subject and not cand_enterprise:
                rejected.append(_reject(slot_id, cand, "subject_unknown",
                                        "材料未登记主体（subject_id/enterprise_id 均为空），不默认归本企业"))
                continue
            if slot_subject_id and cand_subject != slot_subject_id:
                rejected.append(_reject(slot_id, cand, "cross_subject",
                                        f"材料主体 {cand_subject or cand_enterprise} 与槽位主体 {slot_subject_id} 不一致，禁止串企业"))
                continue
            if slot_enterprise_id and cand_enterprise != slot_enterprise_id:
                rejected.append(_reject(slot_id, cand, "cross_subject",
                                        f"材料企业 {cand_enterprise} 与槽位企业 {slot_enterprise_id} 不一致，禁止串企业"))
                continue
            if slot_subject_id and not cand_subject:
                rejected.append(_reject(slot_id, cand, "subject_unknown",
                                        "材料未登记个人主体（仅企业归属），不能命中个人槽位"))
                continue
            if slot_type and _norm_type(cand.get("material_type")) != _norm_type(slot_type):
                rejected.append(_reject(slot_id, cand, "type_mismatch",
                                        f"材料类型 {cand.get('material_type')} 与槽位类型 {slot_type} 不符"))
                continue
            if slot_cert and not _cert_name_match(slot_cert, cand.get("cert_name") or cand.get("name") or ""):
                rejected.append(_reject(slot_id, cand, "type_mismatch",
                                        f"证书名 {cand.get('cert_name') or cand.get('name')} 与槽位要求 {slot_cert} 不符"))
                continue
            if require_validity:
                status = cert_validity_status(cand, base)
                expiry_text = _norm_str(cand.get("expiry"))
                if status == "expired":
                    rejected.append(_reject(slot_id, cand, "expired",
                                            f"材料 {cand.get('material_id')} 有效期 {expiry_text} 早于基准日 {base_date_raw}，不计合格",
                                            {"expiry": expiry_text, "validity_status": status}))
                    continue
                if status != "valid":
                    # 与 personnel._cert_status 四态严格分码：missing→unknown_validity，
                    # 非法日期→invalid_date（复核 C2 要求四例分标，不合并）。
                    code = "unknown_validity" if status == "unknown" else "invalid_date"
                    reason = (f"材料 {cand.get('material_id')} 有效期缺失/无法解析（{expiry_text or '空'}），不计合格"
                              if status == "unknown"
                              else f"材料 {cand.get('material_id')} 有效期 {expiry_text!r} 非合法日期，不计合格")
                    rejected.append(_reject(slot_id, cand, code, reason,
                                            {"expiry": expiry_text, "validity_status": status}))
                    continue
            if cand.get("evidence_registered") is False:
                rejected.append(_reject(slot_id, cand, "evidence_missing",
                                        f"材料 {cand.get('material_id')} 证书证据 {cand.get('evidence_id') or '(空)'} 未登记，不计合格"))
                continue
            qualified.append(cand)

        if qualified:
            chosen = qualified[0]
            entry = {
                "slot_id": slot_id,
                "status": "satisfied",
                "required": required,
                "material": dict(chosen),
                "alternatives": [dict(c) for c in qualified[1:]],
                # A9：多命中择一规则可复算——按材料登记序取第一合格者，其余列 alternatives。
                "selection_rule": "登记序第一合格者",
                "reason": "",
            }
            matched.append(entry)
        else:
            reason = _slot_missing_reason(slot_id, slot_type, rejected)
            pending_code, needed = _slot_pending_details(
                slot_id, slot, rejected, slot_subject_id, slot_enterprise_id,
            )
            entry = {
                "slot_id": slot_id,
                "status": "pending",
                "required": required,
                "material": None,
                "alternatives": [],
                "reason": reason,
                "code": pending_code,
                "needed": needed,
            }
            pending.append(entry)
        entries.append(entry)

    # 固定格式件与 Office 预检（只读；失败逐项报告，不改原件）
    fixed_specs = request.get("fixed_forms") or []
    fixed_results = [verify_fixed_form(spec) for spec in fixed_specs]
    office_specs = request.get("office_files") or []
    identity_terms = _normalize_terms(request.get("identity_terms") or [])
    prechecks = [
        precheck_office_file(spec.get("path") if isinstance(spec, dict) else spec,
                             identity_terms=identity_terms, bid_mode=bid_mode)
        for spec in office_specs
    ]

    required_pending = [p for p in pending if p["required"]]
    fixed_failed = [f for f in fixed_results if not f["ok"]]
    # ok=false 含 error 与 unknowns 未扫完（complete=false）两种阻断
    office_blocked = [p for p in prechecks if not p["ok"] or not p.get("complete", False)]
    blocked = bool(required_pending or fixed_failed or office_blocked)
    complete = not blocked
    return {
        "format": "tenderblueprint-material-assembly",
        "subject": {
            "subject_id": req_subject_id,
            "enterprise_id": req_enterprise_id,
            "name": _norm_str(subject_req.get("name") or subject_req.get("holder_name")),
        },
        "base_date": str(base_date_raw),
        "bid_mode": bid_mode,
        "ok": complete,
        "complete": complete,
        "blocked": blocked,
        "slots": entries,
        "matched": matched,
        "pending": pending,
        "rejected_candidates": rejected,
        "fixed_forms": fixed_results,
        "office_prechecks": prechecks,
        "summary": {
            "slots": len(entries),
            "matched": len(matched),
            "pending": len(pending),
            "required_pending": len(required_pending),
            "rejected": len(rejected),
            "fixed_forms": len(fixed_results),
            "fixed_failed": len(fixed_failed),
            "office_files": len(prechecks),
            "office_blocked": len(office_blocked),
        },
        "scope": "material_assembly_only",
        "limitations": [
            "本报告只判定材料归属/类型/有效期与格式件/Office 预检结果，不代替逐页视觉审核与专家签认",
            "DOCX/PPTX 仅作预检与参考，不进入 Typst 主链；原件不被修改",
        ],
    }


def _reject(slot_id: str, cand: dict, code: str, reason: str, extra: dict | None = None) -> dict:
    entry = {
        "slot_id": slot_id,
        "material_id": cand.get("material_id") or "",
        "subject_id": cand.get("subject_id") or "",
        "enterprise_id": cand.get("enterprise_id") or "",
        "material_type": cand.get("material_type") or "",
        "cert_name": cand.get("cert_name") or cand.get("name") or "",
        "code": code,
        "reason": reason,
    }
    if extra:
        entry.update(extra)
    return entry


def _slot_pending_details(slot_id: str, slot: dict, rejected: list[dict],
                          slot_subject_id: str, slot_enterprise_id: str) -> tuple[str, dict]:
    """pending 结构化明细（复核 P2）：主码 + needed（主体/类型/有效期依据）。

    主码取首要阻断原因（串材>过期>类型>未知主体>不可读/缺哈希>缺件），
    全部同码候选仍可在 rejected_candidates 逐项查。needed 明确写出补件须满足的
    主体、类型、证书名与有效期依据类型，不编造材料。
    """
    own = [r for r in rejected if r["slot_id"] == slot_id]
    order = ["cross_subject", "expired", "type_mismatch", "subject_unknown",
             "not_readable", "hash_missing", "evidence_missing",
             "unknown_validity", "invalid_date"]
    code = "missing_material"
    for want in order:
        if any(r["code"] == want for r in own):
            code = want
            break
    needed = {
        "subject_id": slot_subject_id,
        "enterprise_id": slot_enterprise_id,
        "material_type": _norm_str(_first(slot, "material_type", "type")),
        "cert_name": _norm_str(_first(slot, "cert_name", "certificate_name")),
        "validity": ("基准日内存续的证书/证件（须登记 expiry 与依据，长期有效须 validity_basis）"
                     if _first(slot, "require_validity", default=True) else "不要求有效期核对"),
        "basis": "Source/Evidence 登记（主体、类型、有效期三要素可溯）",
        # A-意见3：区分「无同类型候选 missing_material」与「有同类型全被拒」两类 pending，
        # 后者在本槽 rejected 明细中可溯（material_id 清单），不只给主码。
        "rejected_refs": [r.get("material_id") or "" for r in own],
    }
    return code, needed


def _slot_missing_reason(slot_id: str, slot_type: str, rejected: list[dict]) -> str:
    own = [r for r in rejected if r["slot_id"] == slot_id]
    cross = [r for r in own if r["code"] == "cross_subject"]
    expired = [r for r in own if r["code"] == "expired"]
    parts = [f"槽位 {slot_id} 无合格材料（类型 {slot_type or '未限定'}）"]
    if cross:
        parts.append(f"有 {len(cross)} 件跨主体候选被拒（禁止串企业）")
    if expired:
        parts.append(f"有 {len(expired)} 件过期候选不计合格")
    if not own:
        parts.append("无同类型候选登记")
    return "；".join(parts) + "，记 pending 待补件"


def _normalize_terms(raw) -> list[str]:
    out: list[str] = []
    for item in raw or []:
        if isinstance(item, dict):
            value = item.get("term")
        else:
            value = item
        if isinstance(value, str) and value.strip() and value.strip() not in out:
            out.append(value.strip())
    return out


# ---------------------------------------------------------------------------
# 固定格式件校验：哈希 + 受保护字段，只读不改
# ---------------------------------------------------------------------------


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.rsplit(":", 1)[-1]


def _parse_xml_part(zf: zipfile.ZipFile, part: str):
    try:
        return ET.fromstring(zf.read(part))
    except (KeyError, ET.ParseError, zipfile.BadZipFile):
        return None


def _core_properties(zf: zipfile.ZipFile) -> dict[str, str]:
    """core.xml 属性（本地名 → 文本）；解析失败返回空 dict 并由调用方记问题。"""
    root = _parse_xml_part(zf, CORE_PROPS_PART)
    if root is None:
        return {}
    props: dict[str, str] = {}
    for child in root:
        text = (child.text or "").strip()
        if text:
            props[_local_name(child.tag)] = text
    return props


def _custom_properties(zf: zipfile.ZipFile) -> dict[str, str]:
    root = _parse_xml_part(zf, CUSTOM_PROPS_PART)
    if root is None:
        return {}
    props: dict[str, str] = {}
    for prop in root:
        name = prop.get("name")
        if not name:
            continue
        # 值节点形如 <vt:lpwstr>文本</vt:lpwstr>，本地名为 lpwstr/lpstr/i4 等；
        # 取该 property 的全部文本节点拼接（兼容带包装层与叶子两形态）。
        text = "".join(prop.itertext()).strip()
        if text:
            props[name] = text
    return props


def _package_text(xml_bytes_list: list[bytes]) -> str:
    """把若干 part 的 XML 文本节点拼成可搜索纯文本（去标签）。"""
    pieces: list[str] = []
    for blob in xml_bytes_list:
        try:
            root = ET.fromstring(blob)
        except ET.ParseError:
            continue
        for el in root.iter():
            if el.text and el.text.strip():
                pieces.append(el.text.strip())
    return "\n".join(pieces)


def _read_part(zf: zipfile.ZipFile, name: str) -> bytes:
    try:
        return zf.read(name)
    except (KeyError, zipfile.BadZipFile):
        return b""


# 已知可扫部件（含 OPC 标准部件）：正文/页眉页脚/批注/备注/脚注尾注/
# 修订与人员/图表与绘图/主题与样式/字体表/customXml 与包结构声明。
_KNOWN_SCAN_RE = re.compile(
    r"(^\[Content_Types\]\.xml$|^_rels/\.rels$"
    r"|^word/document\.xml$"
    r"|^word/(header|footer|footnotes|endnotes|comments|commentsExtended|people)\w*\.xml$"
    r"|^word/(settings|styles|fontTable|theme/theme1)\w*\.xml$"
    r"|^word/charts/chart\d*\.xml$|^word/drawings/drawing\d*\.xml$"
    r"|^word/embeddings/[^/]+\.xml$"
    r"|^ppt/slides/slide\d+\.xml$"
    r"|^ppt/notesSlides/notesSlide\d+\.xml$"
    r"|^ppt/comments/comment\d+\.xml$"
    r"|^ppt/charts/chart\d*\.xml$|^ppt/theme/theme\d*\.xml$"
    r"|^customXml/[^/]+\.xml$|^customXml/itemProps\d*\.xml$"
    r"|^docProps/(core|app|custom)\.xml$)"
)
_RELS_PART_RE = re.compile(r"(^|/)_rels/[^/]+\.rels$")
# 二进制/媒体部件：不解析正文，但必须显式记 unknowns（图片文字不扫）
_BINARY_PART_RE = re.compile(
    r"\.(png|jpe?g|gif|bmp|webp|tiff?|emf|wmf|bin|ole|vml)$", re.IGNORECASE
)


def _scannable_parts(names: list[str]) -> tuple[list[str], list[str], list[str]]:
    """把包部件分三类：(已知 XML 全文扫描, 未知部件, 二进制/媒体部件)。

    未知部件不静默放行：由调用方记 ``unknown_part`` warning 并置
    ``complete=false``；二进制（含缩略图/图片）记 ``binary_part_unscanned``。
    """
    known: list[str] = []
    unknown: list[str] = []
    binary: list[str] = []
    for name in names:
        if name.endswith("/"):
            continue
        if _BINARY_PART_RE.search(name) or name == "docProps/thumbnail.jpeg":
            binary.append(name)
        elif _KNOWN_SCAN_RE.match(name) or _RELS_PART_RE.search(name):
            known.append(name)
        elif name.endswith(".xml") or name.endswith(".rels"):
            unknown.append(name)
        else:
            unknown.append(name)
    return known, unknown, binary


def _office_package_texts(zf: zipfile.ZipFile, names: list[str]) -> list[bytes]:
    """收集已知 XML 部件字节供泄漏扫描（调用方另行处理未知/二进制部件）。"""
    known, _unknown, _binary = _scannable_parts(names)
    # core/app/custom 由元数据路径单独扫描，不重复进正文文本
    known = [n for n in known if n not in (CORE_PROPS_PART, APP_PROPS_PART, CUSTOM_PROPS_PART)]
    return [_read_part(zf, n) for n in known]


def verify_fixed_form(spec: dict) -> dict:
    """校验固定格式件（计划书/投标函等只拷不改的原件）。

    ``spec``：``form_id``、``path``、``expected_sha256``、
    ``protected_core_properties``{name: expected}、
    ``protected_custom_properties``{name: expected}、
    ``protected_text``[关键文本片段，须在正文中出现]。
    只读打开；报告含 ``sha256_before/after``（两次须相等）与逐项
    ``checks``。文件缺失/不可读/包损坏均 ``ok=false`` 阻断，不抛异常。
    """
    if not isinstance(spec, dict):
        return {"form_id": "", "ok": False, "issues": ["格式件登记须为对象"], "checks": []}
    form_id = _norm_str(_first(spec, "form_id", "id"))
    path_raw = _norm_str(_first(spec, "path", "file_path"))
    expected_hash = _norm_str(_first(spec, "expected_sha256", "sha256")).lower()
    result: dict = {
        "form_id": form_id,
        "path": path_raw,
        "expected_sha256": expected_hash,
        "sha256_before": "",
        "sha256_after": "",
        "sha256_ok": False,
        "checks": [],
        "issues": [],
        "ok": False,
    }
    path = Path(path_raw)
    if not path_raw or not path.is_file():
        result["issues"].append(f"固定格式件文件不存在: {path_raw or '(空路径)'}")
        return result
    try:
        before = sha256_file(path)
    except OSError as exc:
        result["issues"].append(f"固定格式件不可读: {type(exc).__name__}")
        return result
    result["sha256_before"] = before
    result["sha256_ok"] = bool(expected_hash) and before == expected_hash
    if not expected_hash:
        result["issues"].append("未登记期望哈希 expected_sha256，无法确认未被修改")
    elif not result["sha256_ok"]:
        result["issues"].append(
            f"哈希不一致：期望 {expected_hash[:12]}…，实际 {before[:12]}…，格式件已被修改"
        )
    core_expected = spec.get("protected_core_properties") or {}
    custom_expected = spec.get("protected_custom_properties") or {}
    protected_text = spec.get("protected_text") or []
    if not (core_expected or custom_expected or protected_text):
        # A4 fail-closed：无保护字段清单时不得默默通过，须显式声明未校验保护字段。
        # 哈希本身仍是硬闸（sha256_ok 已单独判），此处仅补保护字段未声明的问题项。
        result["issues"].append("未声明任何受保护字段（protected_* 清单为空），保护字段未校验，不默默通过")
    if core_expected or custom_expected or protected_text:
        try:
            with zipfile.ZipFile(path) as zf:
                actual_core = _core_properties(zf)
                actual_custom = _custom_properties(zf)
                blobs = _office_package_texts(zf, zf.namelist())
                text_blob = _package_text(blobs)
        except (zipfile.BadZipFile, OSError) as exc:
            result["issues"].append(f"Office 包不可读，无法核对受保护字段: {type(exc).__name__}")
        else:
            for name, expected in (core_expected or {}).items():
                actual = actual_core.get(str(name), "")
                ok = actual == str(expected)
                result["checks"].append({
                    "field": f"core:{name}", "expected": str(expected), "actual": actual, "ok": ok,
                })
                if not ok:
                    result["issues"].append(f"受保护字段 core:{name} 不符：期望 {expected!r}，实际 {actual!r}")
            for name, expected in (custom_expected or {}).items():
                actual = actual_custom.get(str(name), "")
                ok = actual == str(expected)
                result["checks"].append({
                    "field": f"custom:{name}", "expected": str(expected), "actual": actual, "ok": ok,
                })
                if not ok:
                    result["issues"].append(f"受保护字段 custom:{name} 不符：期望 {expected!r}，实际 {actual!r}")
            compact_text = re.sub(r"\s+", "", text_blob)
            for frag in protected_text:
                needle = re.sub(r"\s+", "", _norm_str(frag))
                found = bool(needle) and needle in compact_text
                result["checks"].append({
                    "field": "protected_text", "expected": _norm_str(frag), "actual": "found" if found else "missing", "ok": found,
                })
                if not found:
                    result["issues"].append(f"受保护正文缺失关键片段: {_norm_str(frag)[:40]}")
    try:
        result["sha256_after"] = sha256_file(path)
    except OSError:
        result["sha256_after"] = ""
    if result["sha256_after"] != before:
        result["issues"].append("校验期间原件发生变化")
    result["ok"] = bool(result["sha256_ok"] and not result["issues"])
    return result


# ---------------------------------------------------------------------------
# Office 交付预检：元数据 / 外链 / 身份泄漏（只读）
# ---------------------------------------------------------------------------

_IDENTITY_CORE_FIELDS = ("creator", "lastModifiedBy", "title", "subject", "keywords", "category", "description")
_IDENTITY_APP_FIELDS = ("Company", "Manager")


def _scan_relationships(zf: zipfile.ZipFile, base_path: Path) -> list[dict]:
    """扫描全部 .rels：外链、绝对路径目标、http(s) 目标逐项报告。"""
    issues: list[dict] = []
    names = zf.namelist()
    for name in names:
        if not name.endswith(_RELS_SUFFIX):
            continue
        try:
            root = ET.fromstring(zf.read(name))
        except (ET.ParseError, KeyError, zipfile.BadZipFile):
            issues.append({"code": "rels_unparseable", "severity": "error",
                           "location": f"package:{name}", "rel_id": "",
                           "message": f"关系 part 无法解析: {name}"})
            continue
        # 关系目标相对其源 part 目录解析，判断是否逃出包根。
        # word/_rels/document.xml.rels 的源 part 为 word/document.xml，
        # 其目录为 word/；_rels/.rels 的源在包根。
        rels_dir = posixpath.dirname(name)  # word/_rels
        source_dir = posixpath.dirname(rels_dir)  # word（包根 _rels 时为空）
        for rel in root:
            if _local_name(rel.tag) != "Relationship":
                continue
            target = rel.get("Target") or ""
            mode = rel.get("TargetMode") or ""
            rel_type = rel.get("Type") or ""
            rel_id = rel.get("Id") or ""
            loc = f"package:{name}#{rel_id}" if rel_id else f"package:{name}"
            if mode in _EXTERNAL_TARGET_MODES:
                issues.append({"code": "external_relationship", "severity": "error",
                               "location": loc, "rel_id": rel_id, "target": target,
                               "message": f"外链关系（Id={rel_id}，Type={rel_type}）：{target[:120]}"})
            elif _ABSOLUTE_TARGET_RE.match(target):
                issues.append({"code": "absolute_target", "severity": "error",
                               "location": loc, "rel_id": rel_id, "target": target,
                               "message": f"绝对路径目标（Id={rel_id}）：{target[:120]}"})
            elif _URL_TARGET_RE.match(target):
                issues.append({"code": "external_relationship", "severity": "error",
                               "location": loc, "rel_id": rel_id, "target": target,
                               "message": f"URL 外链目标（Id={rel_id}）：{target[:120]}"})
            elif target.startswith("/") or target.startswith("\\"):
                # OPC 关系目标本应为包相对路径（正斜杠分隔）；根绝对
                # （/etc/passwd、\etc\passwd、/word/x）一律阻断。
                issues.append({"code": "package_escape_target", "severity": "error",
                               "location": loc, "rel_id": rel_id, "target": target,
                               "message": f"根绝对关系目标逃出包内相对引用（Id={rel_id}）：{target[:120]}"})
            elif target:
                resolved = posixpath.normpath(posixpath.join(source_dir, target))
                if resolved.startswith("..") or resolved == "..":
                    issues.append({"code": "package_escape_target", "severity": "error",
                                   "location": loc, "rel_id": rel_id, "target": target,
                                   "message": f"关系目标逃出包根（Id={rel_id}）：{target[:120]}"})
    return issues


def _scan_identity_parts(part_texts: dict[str, str], terms: list[str], severity: str) -> list[dict]:
    """逐部件扫身份术语（复核 C5）：定位到部件名，报告只给术语与计数不回显正文。"""
    issues: list[dict] = []
    for part, text in part_texts.items():
        compact = re.sub(r"\s+", "", text or "")
        for term in terms:
            needle = re.sub(r"\s+", "", term)
            if needle and needle in compact:
                issues.append({"code": "identity_leak", "severity": severity,
                               "location": f"package:{part}", "term": term,
                               "message": f"{part} 检出身份术语：{term}"})
    return issues


def _scan_revision_authors(zf: zipfile.ZipFile, names: list[str], mode: str) -> list[dict]:
    """扫描修订/批注作者属性（w:author、w:ins/w:del、w:comment 的 author）。

    暗标下作者属性非空记 error（``revision_author``）；亮标记 warning。
    另把作者属性值并入术语扫描文本由调用方统一检出（见返回值第二路）。
    """
    severity = "error" if mode == "anonymous" else "warning"
    issues: list[dict] = []
    for name in names:
        if not (
            name == "word/document.xml"
            or re.match(r"word/(comments|people)\w*\.xml$", name)
            or re.match(r"ppt/comments/comment\d+\.xml$", name)
        ):
            continue
        root = _parse_xml_part(zf, name)
        if root is None:
            continue
        seen: set[str] = set()
        for el in root.iter():
            author = el.attrib.get("author") or el.attrib.get("w:author")
            # ElementTree 展开命名空间时属性键为 {ns}author
            if not author:
                for key, value in el.attrib.items():
                    if _local_name(key) == "author" and value:
                        author = value
                        break
            if author and author not in seen:
                seen.add(author)
                issues.append({"code": "revision_author", "severity": severity,
                               "location": f"package:{name}", "field": author,
                               "message": f"{name} 含修订/批注作者属性：{author}"})
    return issues


def precheck_office_file(path, *, identity_terms: list[str] | None = None,
                         bid_mode: str = "bright") -> dict:
    """预检单个 DOCX/PPTX 交付件（只读，给报告不改原件）。

    检查：包可读性；core/app/custom 元数据（暗标下作者/公司等身份字段
    非空为 error）；全部 ``.rels`` 外链与绝对目标（根绝对与逃逸一律
    error）；已知 XML 部件（正文/页眉页脚/批注/备注/脚注尾注/图表/
    customXml/修订作者属性）中的身份术语泄漏（暗标 error，亮标
    warning）。未知部件与二进制部件（图片/缩略图等）不静默放行：
    记入 ``unknowns`` 并置 ``complete=false``，未知含术语时另有
    ``identity_leak`` issue。报告含 ``sha256_before/after``（不变）；
    ``ok`` 仅在无 error 且 ``complete`` 时为真。机器未扫部件不得据此
    宣称已全量排查，逐页视觉审核仍不可省略。
    """
    terms = _normalize_terms(identity_terms or [])
    mode = "anonymous" if _norm_str(bid_mode).lower() in ("anonymous", "暗标") else "bright"
    identity_severity = "error" if mode == "anonymous" else "warning"
    path_obj = Path(str(path)) if path is not None else Path("")
    result: dict = {
        "path": str(path_obj),
        "file_type": path_obj.suffix.lower().lstrip(".") or "unknown",
        "sha256_before": "",
        "sha256_after": "",
        "issues": [],
        "unknowns": [],
        "complete": False,
        "ok": False,
        "bid_mode": mode,
    }
    if not str(path_obj) or not path_obj.is_file():
        result["issues"].append({"code": "file_missing", "severity": "error",
                                 "location": "file", "message": f"待预检文件不存在: {path_obj}"})
        result["issue_count"] = 1
        return result
    try:
        before = sha256_file(path_obj)
    except OSError as exc:
        result["issues"].append({"code": "file_unreadable", "severity": "error",
                                 "location": "file", "message": f"文件不可读: {type(exc).__name__}"})
        result["issue_count"] = 1
        return result
    result["sha256_before"] = before

    # 旧格式 OLE 复合文档（.doc/.ppt/.xls）不是 ZIP 包：标 unsupported 不冒充已扫（C7）
    _OLE_HEAD = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    try:
        with path_obj.open("rb") as _fh:
            _head = _fh.read(8)
    except OSError:
        _head = b""
    if _head.startswith(_OLE_HEAD) or result["file_type"] in ("doc", "ppt", "xls"):
        # OLE 头即便扩展名伪装成 docx 也按 unsupported 报告（结构不符）
        result["sha256_after"] = before
        result["issues"].append({
            "code": "unsupported_format", "severity": "error",
            "location": "file",
            "message": "旧格式 OLE 文档（.doc/.ppt/.xls）不是 OOXML ZIP 包，未扫描内容，需转换后重跑",
        })
        result["issue_count"] = 1
        result["error_count"] = 1
        result["warning_count"] = 0
        result["core_properties"] = {}
        result["app_properties"] = {}
        result["custom_properties"] = {}
        result["metadata_fields"] = {"core": [], "app": [], "custom": []}
        return result

    issues: list[dict] = []
    core: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path_obj) as zf:
            names = zf.namelist()
            bad = zf.testzip()
            if bad is not None:
                issues.append({"code": "zip_crc_error", "severity": "error",
                               "location": "package", "message": f"ZIP 成员 CRC 失败: {bad}"})
            # 元数据
            core = _core_properties(zf)
            custom = _custom_properties(zf)
            app_props: dict[str, str] = {}
            app_root = _parse_xml_part(zf, APP_PROPS_PART)
            if app_root is not None:
                for child in app_root:
                    text = (child.text or "").strip()
                    if text:
                        app_props[_local_name(child.tag)] = text
            if mode == "anonymous":
                for field in _IDENTITY_CORE_FIELDS:
                    if core.get(field):
                        issues.append({"code": "metadata_identity", "severity": "error",
                                       "location": f"metadata:core/{field}", "field": field,
                                       "message": f"暗标 core 元数据字段 {field} 非空（作者/标题类身份残留）"})
                for field in _IDENTITY_APP_FIELDS:
                    if app_props.get(field):
                        issues.append({"code": "metadata_identity", "severity": "error",
                                       "location": f"metadata:app/{field}", "field": field,
                                       "message": f"暗标 app 元数据字段 {field} 非空（公司身份残留）"})
            else:
                for field in _IDENTITY_CORE_FIELDS:
                    if core.get(field):
                        issues.append({"code": "metadata_identity", "severity": "warning",
                                       "location": f"metadata:core/{field}", "field": field,
                                       "message": f"core 元数据字段 {field} 非空（亮标仅提示）"})
            # 外链与绝对目标（含根绝对/逃逸）
            issues.extend(_scan_relationships(zf, path_obj))
            # 部件三分：已知 XML 全扫；未知部件除记 unknowns 外也取文本扫术语，
            # 避免 customXml 等已知命名外部件藏术语静默放行。
            known_names, unknown_names, binary_names = _scannable_parts(names)
            unknowns: list[dict] = []
            for part in unknown_names:
                unknowns.append({"code": "unknown_part", "location": f"package:{part}",
                                 "message": f"未识别部件未全文扫描: {part}"})
            for part in binary_names:
                unknowns.append({"code": "binary_part_unscanned", "location": f"package:{part}",
                                 "message": f"二进制/媒体部件未扫描内容（图片文字需视觉审核）: {part}"})
            result["unknowns"] = unknowns
            result["unknown_parts"] = unknown_names
            result["binary_parts"] = binary_names
            # 身份术语逐部件定位（C5）：已知部件 + 未知 XML 部件 + 元数据 part
            revision_issues = _scan_revision_authors(zf, names, mode)
            issues.extend(revision_issues)
            part_texts: dict[str, str] = {}
            for blob_name in [n for n in known_names
                              if n not in (CORE_PROPS_PART, APP_PROPS_PART, CUSTOM_PROPS_PART)]:
                part_texts[blob_name] = _package_text([_read_part(zf, blob_name)])
            for blob_name in unknown_names:
                if blob_name.endswith(".xml"):
                    part_texts[blob_name] = _package_text([_read_part(zf, blob_name)])
            if core:
                part_texts[CORE_PROPS_PART] = "\n".join(
                    f"{k}: {v}" for k, v in sorted(core.items()))
            if custom:
                part_texts[CUSTOM_PROPS_PART] = "\n".join(
                    f"custom:{k}: {v}" for k, v in sorted(custom.items()))
            if app_props:
                part_texts[APP_PROPS_PART] = "\n".join(
                    f"app:{k}: {v}" for k, v in sorted(app_props.items()))
            author_text = "\n".join(
                i.get("field", "") for i in revision_issues if i.get("field")
            )
            if author_text:
                part_texts["word/document.xml#author"] = author_text
            issues.extend(_scan_identity_parts(part_texts, terms, identity_severity))
            # 元数据全量列示（P4：含空值逐项列示，不省略）
            result["core_properties"] = dict(core)
            result["app_properties"] = dict(app_props)
            result["custom_properties"] = dict(custom)
            result["metadata_fields"] = {
                "core": sorted(core.keys()),
                "app": sorted(app_props.keys()),
                "custom": sorted(custom.keys()),
            }
    except (zipfile.BadZipFile, OSError) as exc:
        issues.append({"code": "package_unreadable", "severity": "error",
                       "location": "package", "message": f"Office 包无法打开: {type(exc).__name__}"})

    try:
        result["sha256_after"] = sha256_file(path_obj)
    except OSError:
        result["sha256_after"] = ""
    if result["sha256_after"] != before:
        issues.append({"code": "file_changed_during_scan", "severity": "error",
                       "location": "file", "message": "预检期间原件发生变化"})
    result["issues"] = issues
    result["issue_count"] = len(issues)
    result["error_count"] = sum(1 for i in issues if i.get("severity") == "error")
    result["warning_count"] = sum(1 for i in issues if i.get("severity") == "warning")
    result["core_properties"] = core
    result["complete"] = not result.get("unknowns") and result["error_count"] == 0
    result["ok"] = bool(result["complete"] and result["error_count"] == 0)
    return result


def precheck_office_files(paths, *, identity_terms: list[str] | None = None,
                          bid_mode: str = "bright") -> list[dict]:
    """批量预检，逐文件报告（顺序与入参一致）。"""
    return [
        precheck_office_file(p.get("path") if isinstance(p, dict) else p,
                             identity_terms=identity_terms, bid_mode=bid_mode)
        for p in paths or []
    ]
