"""技术标标准依据随组稿保存，交付前用当前标准库重新核查。"""

import json


def selection_check(request):
    from . import check_project
    from ..distill.compose import ComposeError

    profile = request.get("standards_profile")
    blocks = request.get("standard_blocks")
    if blocks is None:
        blocks = []
    if ((profile is not None and not isinstance(profile, dict))
            or not isinstance(blocks, list) or any(not isinstance(b, dict) for b in blocks)):
        raise ComposeError("standards_invalid", "标准画像或条文引用格式错误")
    result = check_project(stage="selection", profile=profile, blocks=blocks)
    if not result["passed"]:
        raise ComposeError("standards_blocked", "选材标准核查未通过", result)
    return result


def content_check(request, modules, chapters):
    from . import check_project

    profile = request.get("standards_profile")
    blocks = list(request.get("standard_blocks") or [])
    used = {(b["source_module_id"], b["source_block_id"])
            for chapter in chapters for b in chapter["render_blocks"]}
    for module in modules:
        for b in module.get("blocks") or []:
            keys = ("code", "standard_code", "clause_no", "clause")
            if (module["module_id"], b["id"]) in used and any(k in b for k in keys):
                ref = {k: b[k] for k in (*keys, "value", "unit") if k in b}
                blocks.append(dict(ref, block_id=f"{module['module_id']}/{b['id']}"))
    result = check_project(stage="content", profile=profile, blocks=blocks)
    return {"profile": profile, "blocks": blocks, "passed": result["passed"],
            "digest": result.get("digest"), "blockers": result.get("blockers", [])}


def formal_check(root):
    from . import check_project
    from ..quality.export import ExportError

    path = root / "internal" / "coverage.json"
    if not path.is_file():
        return
    try:
        coverage = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        # R3.7：JSON 损坏不得静默 fail-open 放行导出，显式阻断。
        raise ExportError("standards_invalid", f"覆盖报告解析失败，拒绝导出: {exc}") from exc
    if not isinstance(coverage, dict) or "standards" not in coverage:
        return
    snapshot = coverage["standards"]
    try:
        if snapshot["passed"] is not True:
            raise ValueError("标准成稿检查未通过")
        result = check_project(stage="formal_export", profile=snapshot["profile"],
                               blocks=snapshot["blocks"], expected_digest=snapshot["digest"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ExportError("standards_invalid", "标准依据无效，请重新组稿") from exc
    if not result["passed"]:
        raise ExportError("standards_blocked", "标准依据已变化或尚待核实", result)
