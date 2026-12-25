import json
import re
from pathlib import Path

from ..planning.commitments import schedule_section
from ..requirements.response_plan import reconcile
from ..typesetting.build_inputs import digest
from ..workflow.state import ProjectLock, atomic_write_json, atomic_write_text, load_state, safe_project_path
from .modules import escape_typst_literal as esc


def prepare_document(project_dir: Path) -> dict:
    root = Path(project_dir).resolve()
    with ProjectLock(root, purpose="prepare-document"):
        load_state(root)
        return _prepare(root)


def _prepare(root):
    def path(rel):
        return safe_project_path(root, rel)

    request = path("data/authoring.json")
    spec = json.loads(request.read_bytes())
    register = reconcile(root, spec["documents"])
    issues = register["pending"]
    if not register["active"]:
        issues.append({"reason": "no_effective_requirements"})
    report = path("analysis/authoring-result.json")
    config_path = path("data/document_config.json")
    config = json.loads(config_path.read_bytes())
    state = path("analysis/authoring-base.json")
    previous = json.loads(state.read_bytes()) if state.exists() else {}
    result = {"register": register, "blocks": [], "groups": spec.get("groups", []),
              "request_sha256": digest(request), "conflicts": []}
    package = spec["package"]
    source = path(package["path"])
    if (not source.is_file() or not package.get("authorized_by", "").strip()
            or digest(source) != package["sha256"]):
        issues.append({"reason": "package_unavailable"})
    if issues:
        atomic_write_json(report, result)
        return result

    content = json.loads(source.read_bytes())
    if content.get("status") != "approved" or content.get("discipline") != spec["discipline"]:
        issues.append({"reason": "package_not_applicable"})
        atomic_write_json(report, result)
        return result
    register["inputs"][package["path"]] = package["sha256"]
    anonymous = config["bid_mode"] == "anonymous"
    facts, annex, certificate = schedule_section(spec["plan"], anonymous)
    result.update(facts=facts, certificate=certificate)
    if certificate["status"] != "valid":
        issues.append({"reason": "certificate_invalid", "block_id": "manager"})
    chapters, generated, seen = [], {}, set()
    for chapter in content["chapters"]:
        cid = chapter["chapter_id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", cid) or cid.lower() in seen or cid.lower() == "schedule":
            raise ValueError("章节编号重复或无效")
        seen.add(cid.lower())
        lines = ["= " + esc(chapter["title"]), ""]
        for block in chapter["render_blocks"]:
            bid = block["qualified_id"]
            ids = block.get("req_ids") or [block["req_id"]]
            if not set(ids) <= register["active"].keys():
                issues.append({"reason": "stale_requirement", "block_id": bid})
                continue
            text = block["text"]
            if (block.get("discipline", spec["discipline"]) != spec["discipline"]
                    or any(old and old in text for old in spec.get("old_names", []))):
                issues.append({"reason": "foreign_content", "block_id": bid})
                continue
            if re.search(r"\d", text) and block.get("numbers_verified") is not True:
                issues.append({"reason": "unverified_number", "block_id": bid})
                continue
            for key, value in facts.items():
                text = text.replace("{{"+key+"}}", str(value))
            if (anonymous and spec["plan"]["manager"]["name"] in text
                    or any(d not in certificate["dates"] for d in re.findall(r"\d{4}-\d{2}-\d{2}", text))
                    or any(int(n) != facts["peak"] or unit != "人"
                           for n, unit in re.findall(r"峰值[为约：:\s]*(\d+)\s*(人次|人天|人|台|个|组|名)", text))
                    or any(int(n) != facts["duration"] or unit != "工作日"
                           for n, unit in re.findall(r"工期[为约：:\s]*(\d+)\s*(工作日|日历天|天)", text))):
                issues.append({"reason": "commitment_conflict", "block_id": bid})
                continue
            if "{{" in text or not text.strip() or bid in ("manager", "schedule") or any(
                b["block_id"] == bid for b in result["blocks"]
            ):
                issues.append({"reason": "missing_or_duplicate_block", "block_id": bid})
                continue
            if block.get("new_page"):
                lines.append("#pagebreak()")
            lines += ['#metadata((block_id: '+json.dumps(bid, ensure_ascii=False)+'))',
                      '#text('+json.dumps(text, ensure_ascii=False)+')', ""]
            result["blocks"].append(dict(block_id=bid, chapter_id=cid, req_ids=ids, text=text,
                                         title=chapter["title"], evidence_ids=block.get("evidence_ids", []),
                                         source_module=block.get("source_module_id"), package=package["sha256"]))
        rel = f"chapters/response-{cid}.typ"
        chapters.append(dict(id=cid, title=chapter["title"], path=rel))
        generated[rel] = "\n".join(lines).rstrip()+"\n"
    if not chapters or not result["blocks"]:
        issues.append({"reason": "missing_content"})
    rel = "chapters/response-schedule.typ"
    generated[rel] = "= 工期与人员\n\n"+annex+"\n"
    chapters.append(dict(id="schedule", title="工期与人员", path=rel))
    old_paths = set(previous)
    if any(path(rel).is_relative_to(root / "input") for rel in
           [*generated, "analysis/authoring-result.json", "analysis/authoring-base.json", "data/document_config.json"]):
        raise ValueError("输入目录只读")
    untouched = [c for c in config["chapters"] if c["path"] not in old_paths]
    if any(c["path"] in generated for c in untouched):
        issues.append({"reason": "path_collision"})
    if {c.get("id") for c in untouched} & {c["id"] for c in chapters}:
        issues.append({"reason": "chapter_collision"})
    for rel in generated.keys() | old_paths:
        if not rel.startswith("chapters/response-") or not re.fullmatch(r"chapters/response-[\w-]+\.typ", rel):
            raise ValueError("生成路径无效")
        local = path(rel).read_text(encoding="utf-8") if path(rel).exists() else None
        base, incoming = previous.get(rel), generated.get(rel)
        if local != base and local != incoming and (base != incoming or rel.endswith("-schedule.typ")):
            result["conflicts"].append(dict(path=rel, base=base, local=local, incoming=incoming))
        elif local != base and local != incoming and local is None:
            result["conflicts"].append(dict(path=rel, reason="removed_locally"))
    if not issues and not result["conflicts"]:
        for rel, text in generated.items():
            target = path(rel)
            if not target.exists() or target.read_text(encoding="utf-8") == previous.get(rel):
                atomic_write_text(target, text)
        config.update(chapters=untouched + chapters, response_plan=True)
        atomic_write_json(config_path, config)
        atomic_write_json(state, generated)
    atomic_write_json(report, result)
    return result
