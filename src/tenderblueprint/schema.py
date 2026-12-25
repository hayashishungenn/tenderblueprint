"""JSON Schema 定位与校验。

Phase 1 范围：
- 校验项目状态与 data/ 下各类登记文件
- 引用完整性：evidence / requirement / criterion / content_block / issue
- 输入文件 SHA-256 复核

限制：不校验业务语义（例如评分规则是否合理），不替代人工复核。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema

from .resources import resource_root

SCHEMA_ROOT = resource_root("schemas")

# 逻辑名 -> 文件名
SCHEMAS = {
    "project_state": "project-state.schema.json",
    "source": "source.schema.json",
    "evidence": "evidence.schema.json",
    "requirement": "requirement.schema.json",
    "criterion": "criterion.schema.json",
    "engineering_fact": "engineering-fact.schema.json",
    "boq_item": "boq-item.schema.json",
    "work_package": "work-package.schema.json",
    "activity": "activity.schema.json",
    "resource_assignment": "resource-assignment.schema.json",
    "layout_feature": "layout-feature.schema.json",
    "person": "person.schema.json",
    "procedure": "procedure.schema.json",
    "content_block": "content-block.schema.json",
    "issue": "issue.schema.json",
    "model_source": "model-source.schema.json",
    "model_revision": "model-revision.schema.json",
    "model_element": "model-element.schema.json",
    "geometry_asset": "geometry-asset.schema.json",
    "model_view": "model-view.schema.json",
    "model_link": "model-link.schema.json",
    "coordination_issue": "coordination-issue.schema.json",
    "infographic_asset": "infographic-asset.schema.json",
    "conflict": "conflict.schema.json",
    "open_question": "open-question.schema.json",
    "missing_data": "missing-data.schema.json",
    "unit": "unit.schema.json",
    "resource_limit": "resource-limit.schema.json",
    "personnel_requirement": "personnel-requirement.schema.json",
    "document_config": "document-config.schema.json",
    "visual_config": "visual-config.schema.json",
    "scoring_rules": "scoring-rules.schema.json",
    "calendar": "calendar.schema.json",
    "review_plan": "review-plan.schema.json",
    "derive_result": "derive-result.schema.json",
    "standard_version": "standard-version.schema.json",
    "standard_change": "standard-change.schema.json",
    "standard_clause": "standard-clause.schema.json",
    "project_standard_decision": "project-standard-decision.schema.json",
    "gb_taxonomy": "gb-taxonomy.schema.json",
    "engineering_calc_result": "engineering-calc-result.schema.json",
}

# data/ 文件 -> schema 逻辑名
DATA_FILES = {
    "sources.json": "source",
    "evidence.json": "evidence",
    "requirements.json": "requirement",
    "criteria.json": "criterion",
    "engineering_facts.json": "engineering_fact",
    "boq_items.json": "boq_item",
    "work_packages.json": "work_package",
    "activities.json": "activity",
    "resource_assignments.json": "resource_assignment",
    "layout_features.json": "layout_feature",
    "persons.json": "person",
    "procedures.json": "procedure",
    "content_blocks.json": "content_block",
    "issues.json": "issue",
    "model_sources.json": "model_source",
    "model_revisions.json": "model_revision",
    "model_elements.json": "model_element",
    "geometry_assets.json": "geometry_asset",
    "model_views.json": "model_view",
    "model_links.json": "model_link",
    "coordination_issues.json": "coordination_issue",
    "infographic_assets.json": "infographic_asset",
    "conflicts.json": "conflict",
    "open_questions.json": "open_question",
    "missing_data.json": "missing_data",
    "units.json": "unit",
    "resource_limits.json": "resource_limit",
    "personnel_requirements.json": "personnel_requirement",
    "calendars.json": "calendar",
}


class SchemaNotFound(KeyError):
    pass


def load_schema(name: str) -> dict:
    if name not in SCHEMAS:
        raise SchemaNotFound(f"未知 schema: {name}")
    path = SCHEMA_ROOT / SCHEMAS[name]
    if not path.exists():
        raise SchemaNotFound(f"schema 文件缺失: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_document(document: object, name: str) -> list[str]:
    """返回错误消息列表，空列表表示通过。"""
    schema = load_schema(name)
    validator = jsonschema.Draft202012Validator(schema)
    errors = []
    for error in sorted(validator.iter_errors(document), key=lambda e: tuple(str(p) for p in e.path)):
        location = "/".join(str(p) for p in error.absolute_path) or "<root>"
        errors.append(f"{location}: {error.message}")
    if name == "engineering_calc_result" and isinstance(document, dict):
        from .engineering.calc.base import canonical_status, STATUS_INVALID
        try:
            st = canonical_status(document)
        except Exception as exc:  # noqa: BLE001 - 语义校验本身失败必须 fail-closed
            errors.append(f"semantic: canonical_status_failed:{type(exc).__name__}")
        else:
            reasons = st.get("invalid_reasons") if isinstance(st, dict) else None
            if not isinstance(reasons, list):
                errors.append("semantic: invalid_reasons_missing")
            else:
                reasons = [str(r) for r in reasons]
                if reasons:
                    errors.extend(f"semantic: {r}" for r in reasons)
            if not isinstance(st, dict) or st.get("status") not in ("screening_pass", "fail", "blocked", "pending", "invalid"):
                errors.append("semantic: unknown_status")
            elif st.get("status") == STATUS_INVALID and not reasons:
                errors.append("semantic: invalid_status_without_reason")
            checks = document.get("checks")
            if isinstance(checks, list):
                names = [c.get("name") for c in checks if isinstance(c, dict) and isinstance(c.get("name"), str)]
                if len(names) != len(set(names)):
                    errors.append("semantic: duplicate_check_names")
    return errors


class RegistryError(RuntimeError):
    """登记文件缺失/损坏/结构错误。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def load_registry_data(
    path: Path, schema_name: str | None = None, required: bool = False
) -> dict:
    """受控读取登记文件，区分 missing / empty / ok / 错误。

    错误 JSON 和错误结构必须抛出，不得静默当作空数据。
    """
    if not path.exists():
        if required:
            raise RegistryError("registry_missing", f"登记文件不存在: {path}")
        return {"status": "missing", "items": []}
    try:
        raw_text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RegistryError("invalid_encoding", f"登记文件不是有效 UTF-8: {path}", {"error": str(exc)}) from exc
    except OSError as exc:
        raise RegistryError("registry_io", f"登记文件读取失败: {path}", {"error": str(exc)}) from exc
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RegistryError(
            "invalid_json", f"登记文件 JSON 解析失败: {path}", {"error": str(exc)}
        ) from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        items = data["items"]
    elif isinstance(data, list):
        items = data
    else:
        raise RegistryError(
            "invalid_structure", f"登记文件必须是数组或包含 items 数组的对象: {path}"
        )
    if schema_name:
        errors = []
        for index, item in enumerate(items):
            for message in validate_document(item, schema_name):
                errors.append(f"[{index}] {message}")
        if errors:
            raise RegistryError(
                "registry_schema",
                f"登记文件未通过 schema 校验: {path}",
                {"errors": errors[:20], "total_errors": len(errors), "truncated": len(errors) > 20},
            )
    return {"status": "empty" if not items else "ok", "items": items}


def _load_registry(path: Path) -> tuple[list[dict], str | None]:
    """支持纯数组或 {"items": [...]} 两种形式。"""
    try:
        raw_text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [], f"UTF-8 解码失败: {exc}"
    except OSError as exc:
        return [], f"读取失败: {exc}"
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return [], f"JSON 解析失败: {exc}"
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data = data["items"]
    if not isinstance(data, list):
        return [], "登记文件必须是数组或包含 items 数组的对象"
    return data, None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_project(project_dir: Path) -> dict:
    """校验项目状态、登记文件、引用完整性与输入哈希。"""
    project_dir = project_dir.expanduser().resolve()
    errors: list[dict] = []
    warnings: list[dict] = []

    def err(code: str, path: str, message: str) -> None:
        errors.append({"code": code, "path": path, "message": message})

    def warn(code: str, path: str, message: str) -> None:
        warnings.append({"code": code, "path": path, "message": message})

    state_path = project_dir / "project-state.json"
    if not state_path.exists():
        err("state_missing", "project-state.json", "项目状态文件不存在")
        return {"valid": False, "errors": errors, "warnings": warnings}

    try:
        state_raw = state_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        err("state_invalid_encoding", "project-state.json", f"UTF-8 解码失败: {exc}")
        return {"valid": False, "errors": errors, "warnings": warnings}
    except OSError as exc:
        err("state_io_error", "project-state.json", f"读取失败: {exc}")
        return {"valid": False, "errors": errors, "warnings": warnings}
    try:
        state = json.loads(state_raw)
    except json.JSONDecodeError as exc:
        err("state_invalid_json", "project-state.json", f"JSON 解析失败: {exc}")
        return {"valid": False, "errors": errors, "warnings": warnings}

    for message in validate_document(state, "project_state"):
        err("state_schema", "project-state.json", message)

    data_dir = project_dir / "data"
    registries: dict[str, list[dict]] = {}
    id_sets: dict[str, set[str]] = {}
    id_field = {
        "source": "source_id",
        "evidence": "evidence_id",
        "requirement": "req_id",
        "criterion": "criterion_id",
        "engineering_fact": "fact_id",
        "boq_item": "item_id",
        "work_package": "wbs_id",
        "activity": "id",
        "resource_assignment": "assignment_id",
        "layout_feature": "feature_id",
        "person": "person_id",
        "procedure": "procedure_id",
        "content_block": "block_id",
        "issue": "issue_id",
        "model_source": "model_id",
        "model_revision": "revision_id",
        "model_element": "element_id",
        "geometry_asset": "asset_id",
        "model_view": "view_id",
        "model_link": "link_id",
        "coordination_issue": "issue_id",
        "infographic_asset": "infographic_id",
        "conflict": "conflict_id",
        "open_question": "question_id",
        "missing_data": "missing_id",
        "unit": "unit_id",
        "resource_limit": "limit_id",
        "personnel_requirement": "position_id",
        "calendar": "calendar_id",
    }
    for filename, schema_name in DATA_FILES.items():
        path = data_dir / filename
        rel = f"data/{filename}"
        if not path.exists():
            continue
        items, problem = _load_registry(path)
        if problem:
            err("registry_invalid", rel, problem)
            continue
        field = id_field[schema_name]
        ids: set[str] = set()
        # 保留原数组下标，非法记录不参与后续引用解析或提供有效 ID。
        checked: list[dict] = []
        for index, item in enumerate(items):
            messages = validate_document(item, schema_name)
            if messages:
                for message in messages:
                    err("registry_schema", f"{rel}[{index}]", message)
                checked.append({})
                continue
            checked.append(item)
            value = item.get(field)
            if isinstance(value, str):
                if value in ids:
                    err("duplicate_id", f"{rel}[{index}]", f"ID 重复: {value}")
                ids.add(value)
        registries[schema_name] = checked
        id_sets[schema_name] = ids

    def check_refs(
        owner: str,
        items: list[dict],
        field: str,
        target: str,
        target_field: str,
    ) -> None:
        known = id_sets.get(target, set())
        for index, item in enumerate(items):
            refs = item.get(field) or []
            if not isinstance(refs, list):
                continue
            for ref in refs:
                if ref not in known:
                    err(
                        "dangling_reference",
                        f"data/{owner}[{index}].{field}",
                        f"引用了不存在的 {target_field}: {ref}",
                    )

    check_refs("requirements.json", registries.get("requirement", []), "evidence_ids", "evidence", "evidence_id")
    check_refs("criteria.json", registries.get("criterion", []), "evidence_ids", "evidence", "evidence_id")
    check_refs("content_blocks.json", registries.get("content_block", []), "requirement_ids", "requirement", "req_id")
    check_refs("content_blocks.json", registries.get("content_block", []), "criterion_ids", "criterion", "criterion_id")
    check_refs("content_blocks.json", registries.get("content_block", []), "fact_ids", "engineering_fact", "fact_id")

    # issue.criterion_id 是单值引用
    known_criteria = id_sets.get("criterion", set())
    for index, item in enumerate(registries.get("issue", [])):
        ref = item.get("criterion_id")
        if ref and ref not in known_criteria:
            err(
                "dangling_reference",
                f"data/issues.json[{index}].criterion_id",
                f"引用了不存在的评分项: {ref}",
            )

    # 评分项父子引用
    known_criteria_all = id_sets.get("criterion", set())
    for index, item in enumerate(registries.get("criterion", [])):
        parent = item.get("parent_id")
        if parent and parent not in known_criteria_all:
            err(
                "dangling_reference",
                f"data/criteria.json[{index}].parent_id",
                f"引用了不存在的父评分项: {parent}",
            )

    def check_single(
        owner: str, items: list[dict], field: str, target: str, target_field: str,
        *, require_target: bool = False,
    ) -> None:
        known = id_sets.get(target)
        if known is None:
            if not require_target:
                return
            known = set()
        for index, item in enumerate(items):
            ref = item.get(field)
            if isinstance(ref, str) and ref and ref not in known:
                err(
                    "dangling_reference",
                    f"data/{owner}[{index}].{field}",
                    f"引用了不存在的 {target_field}: {ref}",
                )

    def check_list(
        owner: str, items: list[dict], field: str, target: str, target_field: str
    ) -> None:
        known = id_sets.get(target)
        if known is None:
            return
        for index, item in enumerate(items):
            refs = item.get(field)
            if not isinstance(refs, list):
                continue
            for ref in refs:
                if ref not in known:
                    err(
                        "dangling_reference",
                        f"data/{owner}[{index}].{field}",
                        f"引用了不存在的 {target_field}: {ref}",
                    )

    check_single("evidence.json", registries.get("evidence", []), "source_id", "source", "source_id",
                 require_target=True)
    check_single("model_revisions.json", registries.get("model_revision", []), "model_id", "model_source", "model_id")
    check_single("model_elements.json", registries.get("model_element", []), "model_id", "model_source", "model_id")
    check_single("model_elements.json", registries.get("model_element", []), "revision_id", "model_revision", "revision_id")
    check_single("geometry_assets.json", registries.get("geometry_asset", []), "model_id", "model_source", "model_id")
    check_single("geometry_assets.json", registries.get("geometry_asset", []), "revision_id", "model_revision", "revision_id")
    check_single("model_views.json", registries.get("model_view", []), "model_id", "model_source", "model_id")
    check_single("model_views.json", registries.get("model_view", []), "revision_id", "model_revision", "revision_id")
    check_single("model_links.json", registries.get("model_link", []), "model_element_id", "model_element", "element_id")
    check_list("model_sources.json", registries.get("model_source", []), "linked_models", "model_source", "model_id")
    check_list("coordination_issues.json", registries.get("coordination_issue", []), "model_ids", "model_source", "model_id")
    check_list("coordination_issues.json", registries.get("coordination_issue", []), "element_ids", "model_element", "element_id")
    check_list("infographic_assets.json", registries.get("infographic_asset", []), "evidence_ids", "evidence", "evidence_id")
    check_list("conflicts.json", registries.get("conflict", []), "source_ids", "source", "source_id")
    check_list("conflicts.json", registries.get("conflict", []), "evidence_ids", "evidence", "evidence_id")
    check_list("conflicts.json", registries.get("conflict", []), "requirement_ids", "requirement", "req_id")
    check_list("open_questions.json", registries.get("open_question", []), "requirement_ids", "requirement", "req_id")
    check_list("open_questions.json", registries.get("open_question", []), "evidence_ids", "evidence", "evidence_id")
    check_list("work_packages.json", registries.get("work_package", []), "boq_item_ids", "boq_item", "item_id")
    check_list("boq_items.json", registries.get("boq_item", []), "work_package_ids", "work_package", "wbs_id")
    check_single("activities.json", registries.get("activity", []), "work_package_id", "work_package", "wbs_id")
    check_single("resource_assignments.json", registries.get("resource_assignment", []), "activity_id", "activity", "id")

    target_map = {
        "boq": ("boq_item", "item_id"),
        "wbs": ("work_package", "wbs_id"),
        "activity": ("activity", "id"),
        "criterion": ("criterion", "criterion_id"),
        "content_block": ("content_block", "block_id"),
    }
    for index, item in enumerate(registries.get("model_link", [])):
        if not isinstance(item, dict):
            err("invalid_record", f"data/model_links.json[{index}]", "model_link 记录必须为对象")
            continue
        target_type = item.get("target_type")
        target_id = item.get("target_id")
        if not isinstance(target_type, str) or not isinstance(target_id, str):
            if target_type is not None or target_id is not None:
                err("invalid_field", f"data/model_links.json[{index}]", "target_type/target_id 必须为字符串")
            continue
        mapping = target_map.get(target_type)
        if not mapping or not target_id:
            continue
        target_key, target_field = mapping
        known = id_sets.get(target_key)
        if known is not None and target_id not in known:
            err(
                "dangling_reference",
                f"data/model_links.json[{index}].target_id",
                f"引用了不存在的 {target_field}: {target_id}",
            )

    # 输入文件哈希复核
    inputs = state.get("inputs") if isinstance(state, dict) else None
    for index, record in enumerate(inputs if isinstance(inputs, list) else []):
        if not isinstance(record, dict):
            continue
        rel = record.get("path")
        expected = record.get("sha256")
        if not isinstance(rel, str):
            continue
        try:
            input_path = (project_dir / rel).resolve()
            input_path.relative_to(project_dir)
        except ValueError:
            err("input_path_outside_project", f"inputs[{index}]", f"输入路径越界: {rel}")
            continue
        if not input_path.is_file():
            err("input_missing", f"inputs[{index}]", f"登记输入不存在: {rel}")
            continue
        if expected and _sha256(input_path) != expected:
            err("input_hash_mismatch", f"inputs[{index}]", f"输入哈希不匹配: {rel}")

    if not registries:
        warn("no_registries", "data/", "尚未建立任何数据登记文件")

    return {"valid": not errors, "errors": errors, "warnings": warnings}
