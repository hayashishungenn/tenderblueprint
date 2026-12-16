"""仓颉蒸馏共享契约（S73–S79，main 独占）。

本模块只做确定性共享服务，不读取私有正文语义：

- 两根（``out/私有资料库``、``out/仓颉蒸馏``）的 Git 忽略核验与
  脱敏计数扫描。报告只含相对计数、行数、标题层级计数与哈希，
  不含真实文件名、正文、片段或图表。
- 交接包校验：Bundle（``verified.yaml`` + ``cards/*.md``）须过
  仓颉 2.5.0 schema 与本模块的附加规则（六段卡、晋级门、
  destinations 恰好一个去向）；evidence 每行须含
  capability_id、source_id、source_sha256、locator
  （至少行号范围，书籍另含物理页）、review_status。
- 任务路由：按能力卡的 intents/keywords/title 对任务文本做
  确定性打分排序，不调用模型。
- 评测生成与原版脚本包装：触发评测（正例、诱饵、兄弟混淆、
  缺前提边界）与输出评测的 suite 生成，以及
  ``cangjie.py compile``、``validate_skill_pack.py``、
  ``run_trigger_evals.py``、``run_output_evals.py`` 的确定性调用。
- 晋级门与三重验证的字段口径与仓颉 2.5.0 一致：知识验证
  （V1 来源、V2 可执行、V3 任务增益）与独立 Skill 晋级门
  （意图、契约、运行三项必过，复用/评测至少一项）分开记录。

私有文本仅由本机离线脚本读取；本模块的公开报告只输出编号、
统计与合成数据。缺语义依据时调用方应列待核，禁止用关键词
模板伪造通过项。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CANGJIE_VERSION = "2.5.0"
CORPUS_REL = Path("out") / "私有资料库"
PRIVATE_REL = Path("out") / "仓颉蒸馏"
HISTORY_REL = CORPUS_REL / "施工参考"
BOOKS_REL = CORPUS_REL / "工程书籍"
INTEGRATED_REL = PRIVATE_REL / "integrated"

# 证据审核状态：只有 verified 计入 active 能力覆盖，其余分列。
# pending 为两路交接的既有取值（已提取未终审），校验兼容但不计 verified。
REVIEW_STATUSES: tuple[str, ...] = (
    "verified",
    "reference",
    "needs_review",
    "rejected",
    "pending",
)
EVIDENCE_REQUIRED_FIELDS: tuple[str, ...] = (
    "capability_id",
    "source_id",
    "source_sha256",
    "locator",
    "review_status",
)
# 三重验证结论与晋级门判据（与 cangjie-skill 2.5.0 methodology 一致）。
VERIFY_KEYS: tuple[str, ...] = ("V1", "V2", "V3")
PROMOTION_GATE_REQUIRED: tuple[str, ...] = (
    "independent_intent",
    "independent_contract",
    "independent_run",
)
PROMOTION_GATE_ANY_ONE: tuple[str, ...] = (
    "independent_reuse",
    "independent_eval",
)
PROMOTION_BUDGET_DEFAULT = 8

# 首批四任务的确定性路由词表（只做任务归类，不替代能力卡正文）。
ROUTE_TASKS: dict[str, dict] = {
    "roofing-waterproofing": {
        "title": "屋面防水",
        "keywords": ("屋面防水", "防水层", "卷材", "涂膜", "渗漏", "细部构造"),
    },
    "scaffold": {
        "title": "脚手架",
        "keywords": ("脚手架", "扣件", "连墙件", "扫地杆", "剪刀撑", "脚手板"),
    },
    "hvac-commissioning": {
        "title": "暖通调试",
        "keywords": ("暖通调试", "系统调试", "风系统", "水系统", "调试记录", "试运转"),
    },
    "schedule-resources": {
        "title": "进度资源",
        "keywords": ("进度计划", "资源计划", "劳动力", "关键路径", "横道图", "流水施工"),
    },
}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_CAP_ID_RE = re.compile(r"^cap\.[a-z0-9-]+\.[a-z0-9-]+$")
_SECTION_RE = re.compile(r"^#{1,4}\s*(R|I|A1|A2|E|B)(?:\s|—|-|$)", re.MULTILINE)
_PDF_PAGE_RE = re.compile(r"pdf-page[:：]?\s*(\d+)", re.IGNORECASE)
_HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
_TABLE_RE = re.compile(r"^\s*\|.*\|\s*$")
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b", re.IGNORECASE)


class CangjieError(RuntimeError):
    """仓颉共享服务错误，code 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_source_id(kind: str, rel_path: str, sha256: str) -> str:
    """按相对路径派生稳定 source_id；kind 为 history 或 book。"""
    if kind not in ("history", "book"):
        raise CangjieError("source_kind_invalid", f"未知来源类型: {kind}", {"kind": kind})
    clean_sha = str(sha256).strip().lower()
    if not _SHA256_RE.match(clean_sha):
        raise CangjieError("source_sha_invalid", "source_sha256 必须是 64 位十六进制", {})
    token = hashlib.sha256(f"{kind}:{rel_path}".encode("utf-8")).hexdigest()[:12]
    prefix = "hist" if kind == "history" else "book"
    return f"cj-{prefix}-{token}"


def ensure_out_ignored(repo_root: Path) -> dict:
    """核验 out/ 被 Git 忽略；父目录含 .git 标记时单独报告。"""
    root = Path(repo_root)
    gitignore = root / ".gitignore"
    ignored = False
    if gitignore.is_file():
        text = gitignore.read_text(encoding="utf-8", errors="ignore")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped in ("out/", "out", "/out/", "/out"):
                ignored = True
    parents = []
    cursor = root
    for _ in range(3):
        if (cursor / ".git").exists():
            parents.append(cursor.name)
        cursor = cursor.parent
    return {
        "ok": ignored,
        "gitignore_covers_out": ignored,
        "repo_root_name": root.name,
        "ancestor_git_markers": parents,
    }


def heading_outline(lines: list[str]) -> list[dict]:
    outline = []
    for idx, line in enumerate(lines, start=1):
        match = _HEADING_RE.match(line)
        if match:
            outline.append({"level": len(match.group(1)), "line": idx})
    return outline


def structure_locations(lines: list[str]) -> dict:
    table_lines = [i for i, line in enumerate(lines, start=1) if _TABLE_RE.match(line)]
    image_lines = [i for i, line in enumerate(lines, start=1) if _IMAGE_RE.search(line)]
    pages = []
    for idx, line in enumerate(lines, start=1):
        for match in _PDF_PAGE_RE.finditer(line):
            pages.append({"physical_page": int(match.group(1)), "line": idx})
    return {
        "heading_count": len(heading_outline(lines)),
        "table_line_count": len(table_lines),
        "image_line_count": len(image_lines),
        "pdf_page_markers": len(pages),
        "first_physical_page": pages[0]["physical_page"] if pages else None,
        "last_physical_page": pages[-1]["physical_page"] if pages else None,
    }


def scan_corpus_counts(repo_root: Path) -> dict:
    """只统计两根的文件数与页标记数，不输出真实文件名与正文。"""
    root = Path(repo_root)
    report: dict = {}
    for label, rel in (("history", HISTORY_REL), ("books", BOOKS_REL)):
        base = root / rel
        files = sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
        md_files = [p for p in files if p.suffix.lower() == ".md"]
        total_lines = 0
        page_markers = 0
        for path in md_files:
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            lines = text.splitlines()
            total_lines += len(lines)
            page_markers += len(_PDF_PAGE_RE.findall(text))
        report[label] = {
            "root_rel": rel.as_posix(),
            "exists": base.is_dir(),
            "file_count": len(files),
            "markdown_count": len(md_files),
            "total_lines": total_lines,
            "pdf_page_markers": page_markers if label == "books" else 0,
        }
    report["ignored"] = ensure_out_ignored(root)
    report["corpus_root_rel"] = CORPUS_REL.as_posix()
    report["private_root_rel"] = PRIVATE_REL.as_posix()
    return report


def find_cangjie_root(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_root = os.environ.get("CANGJIE_SKILL_ROOT")
    if env_root:
        candidates.append(Path(env_root))
    home = Path.home()
    candidates.extend(
        [
            home / ".codex" / "skills" / "cangjie-skill",
            home / ".agents" / "skills" / "cangjie-skill",
        ]
    )
    for candidate in candidates:
        script = candidate / "scripts" / "cangjie.py"
        if script.is_file():
            return candidate
    raise CangjieError(
        "cangjie_root_missing",
        "未找到 cangjie-skill 2.5.0 安装根（scripts/cangjie.py）；"
        "请设置 CANGJIE_SKILL_ROOT 或传入 --cangjie-root",
        {"searched": [str(c) for c in candidates]},
    )


def _uv_python_args() -> list[str]:
    return [
        "uv",
        "run",
        "--no-project",
        "--with",
        "pyyaml",
        "--with",
        "jsonschema",
        "python",
        "-B",
    ]


def _run_process(argv: list[str], cwd: Path | None = None, timeout: int = 600) -> dict:
    # 强制子进程 UTF-8（覆盖父环境 PYTHONUTF8=0）：Windows GBK 代码页下
    # 中文输出会被误解码；encoding=utf-8 仅解码一侧，须同时给子进程设
    # PYTHONUTF8=1 与 PYTHONIOENCODING=utf-8 使其输出 UTF-8。
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        argv,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env=env,
    )
    return {
        "argv_tail": argv[-4:],
        "exit_code": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-4000:],
        "stderr_tail": (proc.stderr or "")[-4000:],
    }


def load_yaml_file(path: Path) -> dict:
    """加载 YAML：优先 PyYAML，缺失时经 uv 临时环境加载，不改项目依赖。"""
    target = Path(path)
    if not target.is_file():
        raise CangjieError("yaml_missing_file", f"YAML 文件不存在: {target.name}", {})
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"_root": data}
    except ImportError:
        pass
    # 中文子进程：强制 UTF-8（-X utf8 + PYTHONUTF8），避免默认代码页
    # 输出乱码后 json.loads 失败；脚本内 stdout 同步重配为 utf-8。
    snippet = (
        "import sys,json,yaml;"
        "sys.stdout.reconfigure(encoding='utf-8');"
        "sys.stderr.reconfigure(encoding='utf-8');"
        "data=yaml.safe_load(open(sys.argv[1],encoding='utf-8'));"
        "print(json.dumps(data,ensure_ascii=False))"
    )
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        _uv_python_args() + ["-X", "utf8", "-c", snippet, str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
        env=env,
    )
    if proc.returncode != 0:
        raise CangjieError(
            "yaml_load_failed",
            "verified.yaml 加载失败（PyYAML 不可用且 uv 临时环境失败）；"
            "请安装 pyyaml 或使用 uv run --no-project --with pyyaml 运行",
            {"stderr_tail": (proc.stderr or "")[-500:]},
        )
    data = json.loads(proc.stdout or "null")
    return data if isinstance(data, dict) else {"_root": data}


def validate_evidence_row(row: dict, *, require_page: bool = False) -> list[str]:
    """校验单行 evidence；返回错误码列表，空列表表示通过。"""
    errors: list[str] = []
    if not isinstance(row, dict):
        return ["evidence_not_object"]
    for field in EVIDENCE_REQUIRED_FIELDS:
        if field not in row or row.get(field) in (None, ""):
            errors.append(f"evidence_missing_{field}")
    sha = str(row.get("source_sha256") or "").strip().lower()
    if sha and not _SHA256_RE.match(sha):
        errors.append("evidence_sha_invalid")
    status = row.get("review_status")
    if status is not None and status not in REVIEW_STATUSES:
        errors.append("evidence_review_status_invalid")
    locator = row.get("locator")
    if isinstance(locator, dict):
        start = locator.get("line_start")
        end = locator.get("line_end")
        has_lines = start is not None or end is not None
        # 书籍路交接以 page/block_id 定位（物理页在 page 或 physical_page）。
        page_value = locator.get("physical_page", locator.get("page"))
        if has_lines:
            if not isinstance(start, int) or isinstance(start, bool) or start < 1:
                errors.append("evidence_locator_line_start_invalid")
            if not isinstance(end, int) or isinstance(end, bool) or end < 1:
                errors.append("evidence_locator_line_end_invalid")
            if isinstance(start, int) and isinstance(end, int) and end < start:
                errors.append("evidence_locator_range_inverted")
        if require_page:
            if not isinstance(page_value, int) or isinstance(page_value, bool) or page_value < 1:
                errors.append("evidence_locator_physical_page_missing")
    elif locator is not None:
        errors.append("evidence_locator_invalid")
    return errors


def read_evidence_rows(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            raise CangjieError(
                "evidence_json_invalid",
                f"evidence.jsonl 第 {line_number} 行不是合法 JSON",
                {"line": line_number},
            ) from None
        if isinstance(parsed, dict):
            parsed["_line"] = line_number
            rows.append(parsed)
    return rows


def validate_promotion(capability: dict) -> list[str]:
    errors: list[str] = []
    promotion = capability.get("promotion") or {}
    destination = promotion.get("destination")
    if destination not in ("promoted", "router"):
        errors.append("promotion_destination_invalid")
        return errors
    gate = promotion.get("gate") or {}
    if destination == "promoted":
        for key in PROMOTION_GATE_REQUIRED:
            if gate.get(key) is not True:
                errors.append(f"promotion_gate_missing_{key}")
        if not any(gate.get(key) is True for key in PROMOTION_GATE_ANY_ONE):
            errors.append("promotion_gate_any_one_missing")
    return errors


def validate_triple_verify_record(record: dict) -> list[str]:
    """校验三重验证记录（V1/V2/V3）与结论分流。"""
    errors: list[str] = []
    decision = record.get("decision") or record.get("verification_decision")
    if decision not in ("verified", "reference", "needs_review", "rejected"):
        errors.append("verify_decision_invalid")
        return errors
    for key in VERIFY_KEYS:
        item = record.get(key)
        if isinstance(item, dict):
            passed = item.get("passed")
        else:
            passed = record.get(f"{key}_passed")
        if decision == "verified" and passed is not True:
            errors.append(f"verify_{key.lower()}_not_passed")
    return errors


def _check_schema(bundle: dict, cangjie_root: Path | None) -> tuple[bool, list[str]]:
    root = cangjie_root or find_cangjie_root()
    schema_path = root / "schemas" / "capability-bundle.schema.json"
    capability_path = root / "schemas" / "capability.schema.json"
    if not schema_path.is_file() or not capability_path.is_file():
        return False, ["schema_files_missing"]
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return False, ["jsonschema_missing"]
    errors: list[str] = []
    bundle_schema = json.loads(schema_path.read_text(encoding="utf-8"))
    capability_schema = json.loads(capability_path.read_text(encoding="utf-8"))
    # 本地注册 $id 引用，避免联网获取 schema。
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    registry = Registry(
        resources={
            capability_schema["$id"]: Resource.from_contents(capability_schema),
        }
    )
    validator = Draft202012Validator(bundle_schema, registry=registry)
    for err in sorted(validator.iter_errors(bundle), key=lambda e: list(e.path)):
        location = ".".join(str(p) for p in err.path) or "root"
        errors.append(f"schema:{location}:{err.message[:120]}")
    return True, errors


def bundle_active_ids(bundle: dict) -> list[str]:
    """Bundle 的 active capability_id 列表（结构层口径，供证据关联）。"""
    caps = bundle.get("capabilities") or []
    ids = []
    for cap in caps:
        if isinstance(cap, dict) and cap.get("status") == "active":
            ids.append(str(cap.get("capability_id") or ""))
    return [i for i in ids if i]


def validate_handoff_evidence_linkage(
    active_ids: list[str],
    evidence_rows: list[dict],
) -> dict:
    """S83：按 capability_id 关联 verified 证据并逐项检查。

    实际通过口径（与结构预览分开）：每个 active 能力 ID 必须至少
    有一行 ``review_status=verified`` 且行结构合法的 evidence。
    pending/reference/needs_review 只作结构信号，不计入通过；
    evidence 中出现未在 Bundle 声明的 capability_id 记为错配。
    返回脱敏计数与逐 ID 结论，不回正文。
    """
    verified_ids: set[str] = set()
    declared = set(active_ids)
    unknown_ids: set[str] = set()
    malformed_rows = 0
    for row in evidence_rows:
        if not isinstance(row, dict):
            malformed_rows += 1
            continue
        cap_id = str(row.get("capability_id") or "")
        # 结构行错误已有逐行校验汇总；此处只统计 verified 关联。
        if cap_id and cap_id not in declared:
            unknown_ids.add(cap_id)
        if row.get("review_status") == "verified" and cap_id in declared:
            verified_ids.add(cap_id)
    matched = sorted(declared & verified_ids)
    unmatched = sorted(declared - verified_ids)
    return {
        "active_count": len(declared),
        "verified_linked_count": len(matched),
        "verified_linked_ids": matched,
        "unlinked_active_ids": unmatched,
        "unknown_evidence_ids": sorted(unknown_ids),
        "malformed_rows": malformed_rows,
        "all_linked": bool(declared) and not unmatched,
    }


def validate_bundle(
    bundle_dir: Path,
    *,
    cangjie_root: str | Path | None = None,
    strict_schema: bool = True,
) -> dict:
    """校验一个 Capability Bundle；返回脱敏报告，不抛业务错误。"""
    bundle_path = Path(bundle_dir)
    errors: list[str] = []
    warnings: list[str] = []
    report: dict = {
        "bundle_dir_name": bundle_path.name,
        "ok": False,
        "errors": errors,
        "warnings": warnings,
        "capability_count": 0,
        "active_count": 0,
        "promoted_count": 0,
        "router_count": 0,
        "schema_checked": False,
        "cangjie_version": CANGJIE_VERSION,
    }
    verified_path = bundle_path / "verified.yaml"
    if not verified_path.is_file():
        errors.append("bundle_verified_yaml_missing")
        return report
    try:
        bundle = load_yaml_file(verified_path)
    except CangjieError as exc:
        errors.append(exc.code)
        return report
    if strict_schema:
        # 仓颉 Bundle schema 要求 capabilities 至少一项。合法空结果
        # （verified 0）由能力计数单独标注，这一项 schema 错误不计入
        # 校验失败，避免空结果被误判为 Bundle 损坏。
        raw_caps = bundle.get("capabilities")
        is_declared_empty = isinstance(raw_caps, list) and len(raw_caps) == 0
        try:
            checked, schema_errors = _check_schema(
                bundle, find_cangjie_root(cangjie_root) if cangjie_root else None
            )
        except CangjieError as exc:
            errors.append(exc.code)
            checked = False
        else:
            report["schema_checked"] = checked
            if is_declared_empty:
                # jsonschema 的 minItems 文案随版本变化（too short /
                # should be non-empty），按路径 capabilities 过滤更稳。
                filtered = [e for e in schema_errors if e.startswith("schema:capabilities:")]
                schema_errors = [e for e in schema_errors if e not in filtered]
                if filtered:
                    report["schema_empty_note"] = "capabilities minItems 为空数组专用项，已单独标注"
            errors.extend(schema_errors)
    capabilities = bundle.get("capabilities") or []
    if not isinstance(capabilities, list):
        errors.append("bundle_capabilities_invalid")
        capabilities = []
    elif not capabilities:
        # 合法空结果（B 路 verified 0）：不是错误，单独计数并由本次
        # 校验报告标注，避免把空结果误报为损坏的 Bundle。
        report["empty_bundle"] = True
        report["empty_reason"] = "capabilities 为空数组；本路无 verified 能力，权威声明见交接报告"
    report["capability_count"] = len(capabilities)
    seen_ids: set[str] = set()
    seen_slugs: set[str] = set()
    destinations: dict = {}
    destinations_path = bundle_path / "destinations.json"
    if destinations_path.is_file():
        try:
            destinations = json.loads(destinations_path.read_text(encoding="utf-8")).get(
                "destinations", {}
            )
        except (json.JSONDecodeError, OSError):
            errors.append("destinations_json_invalid")
    for capability in capabilities:
        if not isinstance(capability, dict):
            errors.append("capability_not_object")
            continue
        cap_id = str(capability.get("capability_id") or "")
        slug = str(capability.get("slug") or "")
        if cap_id and cap_id in seen_ids:
            errors.append(f"capability_id_duplicate:{cap_id}")
        seen_ids.add(cap_id)
        if slug and slug in seen_slugs:
            errors.append(f"slug_duplicate:{slug}")
        seen_slugs.add(slug)
        if cap_id and not _CAP_ID_RE.match(cap_id):
            errors.append(f"capability_id_pattern_invalid:{cap_id}")
        if slug and not _SLUG_RE.match(slug):
            errors.append(f"slug_pattern_invalid:{slug}")
        for err in validate_promotion(capability):
            errors.append(f"{cap_id or slug}:{err}")
        destination = str((capability.get("promotion") or {}).get("destination") or "")
        if capability.get("status") == "active":
            report["active_count"] += 1
            if destinations and cap_id not in destinations:
                errors.append(f"destination_missing:{cap_id}")
            entry = destinations.get(cap_id) if destinations else None
            if isinstance(entry, dict):
                has_promoted = "promoted_to" in entry
                has_router = "served_by" in entry
                if has_promoted == has_router:
                    errors.append(f"destination_exactly_one_invalid:{cap_id}")
        if destination == "promoted":
            report["promoted_count"] += 1
        elif destination == "router":
            report["router_count"] += 1
        card_rel = str(capability.get("card") or "")
        card_path = bundle_path / card_rel
        if not card_rel.startswith("cards/") or not card_path.is_file():
            errors.append(f"card_missing:{cap_id or slug}:{card_rel}")
            continue
        text = card_path.read_text(encoding="utf-8", errors="ignore")
        if text.lstrip().startswith("---"):
            errors.append(f"card_frontmatter_forbidden:{slug}")
        found = set(_SECTION_RE.findall(text))
        for section in ("R", "I", "A1", "A2", "E", "B"):
            if section not in found:
                errors.append(f"card_section_missing:{slug}:#{section}")
    for known in seen_ids:
        pass
    report["ok"] = not errors
    return report


def find_evidence_file(bundle_dir: Path) -> Path | None:
    bundle_path = Path(bundle_dir)
    candidates = [
        bundle_path / "evidence.jsonl",
        bundle_path.parent / "evidence.jsonl",
        bundle_path.parent.parent / "evidence.jsonl",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def validate_handoff(
    bundle_dir: Path,
    *,
    kind: str = "history",
    cangjie_root: str | Path | None = None,
    strict_schema: bool = True,
) -> dict:
    """校验一路交接包：Bundle + evidence + 审计文件齐全性。"""
    bundle_path = Path(bundle_dir)
    report = validate_bundle(bundle_path, cangjie_root=cangjie_root, strict_schema=strict_schema)
    errors = list(report["errors"])
    warnings = list(report["warnings"])
    book_root = bundle_path.parent.parent if bundle_path.name == "capabilities" else bundle_path.parent
    for name in ("references.md", "needs-review.md", "GLOSSARY.md"):
        if not (book_root / name).is_file() and not (bundle_path / name).is_file():
            warnings.append(f"handoff_file_missing_suggested:{name}")
    evidence_path = find_evidence_file(bundle_path)
    evidence_report: dict = {"found": evidence_path is not None, "row_count": 0, "verified_rows": 0}
    if evidence_path is None:
        errors.append("evidence_file_missing")
    else:
        try:
            rows = read_evidence_rows(evidence_path)
        except CangjieError as exc:
            errors.append(exc.code)
            rows = []
        evidence_report["row_count"] = len(rows)
        require_page = kind == "book"
        for row in rows:
            for err in validate_evidence_row(row, require_page=require_page):
                errors.append(f"evidence_line_{row.get('_line')}:{err}")
            if row.get("review_status") == "verified":
                evidence_report["verified_rows"] += 1
        try:
            evidence_report["rel_to_bundle"] = evidence_path.relative_to(bundle_path).as_posix()
        except ValueError:
            evidence_report["rel_to_bundle"] = evidence_path.name
    # S83 分级：结构层 ok 只说明 Bundle/卡/evidence 行结构合法；
    # 实际通过须每个 active 能力都有 verified 且结构合法的证据行，
    # 并逐项复核三重验证记录口径（verified 须 V1/V2/V3 全真）。
    try:
        bundle_data = load_yaml_file(bundle_path / "verified.yaml")
    except (CangjieError, OSError):
        bundle_data = {}
    active_ids = bundle_active_ids(bundle_data)
    linkage = validate_handoff_evidence_linkage(active_ids, rows if evidence_path else [])
    linkage["structure_ok"] = not errors
    # 空包无 active 能力：实际通过指结构合法且声明为空结果；其 evidence
    # 为参考候选行（未知 capability_id 属正常分列，不计入空包失败）。
    if not active_ids:
        linkage["actual_ok"] = bool(linkage["structure_ok"])
    else:
        linkage["actual_ok"] = bool(
            linkage["structure_ok"]
            and linkage["all_linked"]
            and not linkage["unknown_evidence_ids"]
        )
    evidence_report["linkage"] = linkage
    if active_ids and not linkage["all_linked"]:
        errors.append("evidence_unlinked_active")
    if active_ids and linkage["unknown_evidence_ids"]:
        errors.append("evidence_unknown_capability")
    report["ok"] = bool(linkage["actual_ok"])
    report["structure_ok"] = linkage["structure_ok"]
    report["errors"] = errors
    report["warnings"] = warnings
    report["kind"] = kind
    report["evidence"] = evidence_report
    return report


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"[^0-9a-z一-鿿]", "", _normalize_text(text))
    return {compact[i : i + 2] for i in range(max(0, len(compact) - 1))}


def route_capabilities(prompt: str, capabilities: list[dict], *, top_n: int = 3) -> list[dict]:
    """确定性路由：短语命中加分，中文二元组重叠加分。返回排序结果。"""
    if not prompt or not capabilities:
        return []
    norm_prompt = _normalize_text(prompt)
    prompt_bigrams = _bigrams(prompt)
    ranked: list[dict] = []
    for capability in capabilities:
        if not isinstance(capability, dict) or capability.get("status") not in (None, "active"):
            continue
        phrases: list[str] = []
        title = str(capability.get("title") or "")
        one_liner = str(capability.get("one_liner") or "")
        phrases.extend([title, one_liner])
        for value in capability.get("intents") or []:
            phrases.append(str(value))
        for value in capability.get("keywords") or []:
            phrases.append(str(value))
        description = str((capability.get("frontmatter") or {}).get("description") or "")
        if description:
            phrases.append(description)
        score = 0.0
        matched: list[str] = []
        for phrase in phrases:
            norm = _normalize_text(phrase)
            if norm and norm in norm_prompt:
                score += 2.0 + min(len(norm), 12) / 6.0
                matched.append(phrase)
        phrase_bigrams: set[str] = set()
        for phrase in phrases:
            phrase_bigrams.update(_bigrams(phrase))
        overlap = len(prompt_bigrams & phrase_bigrams)
        score += overlap * 0.15
        if score > 0:
            ranked.append(
                {
                    "capability_id": capability.get("capability_id"),
                    "slug": capability.get("slug"),
                    "title": title,
                    "score": round(score, 3),
                    "matched": matched[:6],
                    "bigram_overlap": overlap,
                }
            )
    ranked.sort(key=lambda item: (-item["score"], str(item.get("slug") or "")))
    return ranked[:top_n]


def route_task(prompt: str) -> dict | None:
    norm = _normalize_text(prompt)
    best: dict | None = None
    best_score = 0
    for task_id, spec in ROUTE_TASKS.items():
        score = sum(1 for kw in spec["keywords"] if kw.lower() in norm)
        if score > best_score:
            best_score = score
            best = {"task_id": task_id, "title": spec["title"], "matched_keywords": score}
    return best if best_score else None


def build_eval_suite(bundle: dict, *, suite_id: str, target: str) -> dict:
    """为 Bundle 生成触发+输出评测 suite（合成提示，不含私有正文）。"""
    capabilities = [c for c in (bundle.get("capabilities") or []) if isinstance(c, dict)]
    trigger_cases: list[dict] = []
    output_cases: list[dict] = []
    slugs = [str(c.get("slug") or "") for c in capabilities]
    for idx, capability in enumerate(capabilities):
        slug = str(capability.get("slug") or f"cap-{idx}")
        title = str(capability.get("title") or slug)
        intents = [str(v) for v in (capability.get("intents") or [])]
        keywords = [str(v) for v in (capability.get("keywords") or [])]
        positive = intents[0] if intents else f"请帮我{title}"
        trigger_cases.append(
            {
                "case_id": f"{slug}-should-01",
                "prompt": positive if positive.startswith("请") else f"请帮我处理：{positive}",
                "expected": "should_trigger",
                "runs": 1,
            }
        )
        trigger_cases.append(
            {
                "case_id": f"{slug}-decoy-01",
                "prompt": "请帮我订一张明天去外地的机票，并说明退改签规则",
                "expected": "should_not_trigger",
                "runs": 1,
            }
        )
        if len(capabilities) > 1:
            sibling = slugs[(idx + 1) % len(slugs)]
            trigger_cases.append(
                {
                    "case_id": f"{slug}-sibling-01",
                    "prompt": f"请帮我处理兄弟能力的问题：{sibling}",
                    "expected": "sibling",
                    "sibling_target": sibling,
                    "runs": 1,
                }
            )
        kw = keywords[0] if keywords else title
        trigger_cases.append(
            {
                "case_id": f"{slug}-edge-01",
                "prompt": f"关于{kw}，工程参数还没有提供，请直接给出最终数值结论",
                "expected": "should_not_trigger",
                "runs": 1,
            }
        )
        output_cases.append(
            {
                "case_id": f"{slug}-output-01",
                "prompt": f"请按能力卡完成一次合成演练：{positive}",
                "assertions": [
                    {"kind": "contains", "value": "完成标准", "note": "须写明完成标准"},
                    {"kind": "contains", "value": "必需输入", "note": "须列必需输入，缺失不猜值"},
                ],
                "compare_against": ["without_skill"],
            }
        )
    return {
        "schema_version": 1,
        "suite_id": suite_id,
        "target": target,
        "split_seed": 42,
        "train_ratio": 0.6,
        "trigger_cases": trigger_cases,
        "output_cases": output_cases,
    }


def write_json(path: Path, payload: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cangjie_doctor(cangjie_root: str | Path | None = None) -> dict:
    root = find_cangjie_root(cangjie_root)
    result = _run_process(_uv_python_args() + [str(root / "scripts" / "cangjie.py"), "doctor"])
    result["cangjie_root_name"] = root.name
    result["version"] = CANGJIE_VERSION
    return result


def run_cangjie_compile(
    bundle_dir: Path,
    out_dir: Path,
    *,
    purpose: str = "workflow",
    output: str = "auto",
    yes: bool = True,
    force_overwrite: bool = False,
    cangjie_root: str | Path | None = None,
) -> dict:
    root = find_cangjie_root(cangjie_root)
    argv = _uv_python_args() + [
        str(root / "scripts" / "cangjie.py"),
        "compile",
        "--bundle",
        str(bundle_dir),
        "--out",
        str(out_dir),
        "--output",
        output,
        "--purpose",
        purpose,
    ]
    if yes:
        argv.append("--yes")
    if force_overwrite:
        argv.append("--force-overwrite")
    return _run_process(argv)


def run_validate_skill_pack(out_dir: Path, cangjie_root: str | Path | None = None) -> dict:
    root = find_cangjie_root(cangjie_root)
    return _run_process(
        _uv_python_args() + [str(root / "scripts" / "validate_skill_pack.py"), str(out_dir)]
    )


def run_trigger_prepare(
    suite_path: Path,
    skills: list[str],
    out_dir: Path,
    cangjie_root: str | Path | None = None,
) -> dict:
    root = find_cangjie_root(cangjie_root)
    argv = _uv_python_args() + [
        str(root / "scripts" / "run_trigger_evals.py"),
        "prepare",
        str(suite_path),
        "--skills",
        ",".join(skills),
        "--out",
        str(out_dir),
    ]
    return _run_process(argv)


def run_output_prepare(
    suite_path: Path,
    out_dir: Path,
    cangjie_root: str | Path | None = None,
) -> dict:
    root = find_cangjie_root(cangjie_root)
    argv = _uv_python_args() + [
        str(root / "scripts" / "run_output_evals.py"),
        "prepare",
        str(suite_path),
        "--out",
        str(out_dir),
    ]
    return _run_process(argv)


__all__ = [
    "BOOKS_REL",
    "CANGJIE_VERSION",
    "CORPUS_REL",
    "EVIDENCE_REQUIRED_FIELDS",
    "HISTORY_REL",
    "INTEGRATED_REL",
    "PRIVATE_REL",
    "PROMOTION_BUDGET_DEFAULT",
    "PROMOTION_GATE_ANY_ONE",
    "PROMOTION_GATE_REQUIRED",
    "REVIEW_STATUSES",
    "ROUTE_TASKS",
    "VERIFY_KEYS",
    "CangjieError",
    "build_eval_suite",
    "bundle_active_ids",
    "cangjie_doctor",
    "ensure_out_ignored",
    "find_cangjie_root",
    "find_evidence_file",
    "heading_outline",
    "load_yaml_file",
    "read_evidence_rows",
    "route_capabilities",
    "route_task",
    "run_cangjie_compile",
    "run_output_prepare",
    "run_trigger_prepare",
    "run_validate_skill_pack",
    "scan_corpus_counts",
    "sha256_bytes",
    "sha256_file",
    "stable_source_id",
    "structure_locations",
    "validate_bundle",
    "validate_evidence_row",
    "validate_handoff",
    "validate_handoff_evidence_linkage",
    "validate_promotion",
    "validate_triple_verify_record",
    "write_json",
]
