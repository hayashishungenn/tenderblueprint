import hashlib
import json
import os
import re
from pathlib import Path

from ..resources import resource_root
from ..workflow.state import safe_project_path


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compiler_paths(root: Path, stdout: str) -> set[str]:
    paths = set()
    for name in json.loads(stdout)["inputs"]:
        path = Path(os.path.realpath(name))
        if os.name == "nt":
            path = Path(str(path).removeprefix("\\\\?\\"))
        paths.add(path.relative_to(root).as_posix())
    return paths


def source_inputs(root: Path, config: dict) -> dict:
    files = {"data/document_config.json", *(ch["path"] for ch in config["chapters"])}
    templates = resource_root("templates") / "document"
    resources = {"base.typ", "components.typ"}
    profile = str(config.get("style_profile") or "").strip()
    if profile:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", profile):
            raise ValueError("样式名称不合法")
        name = f"profiles/{profile}.json"
        if (templates / name).is_file():
            resources.add(name)
        else:
            files.add(f"data/style_profiles/{profile}.json")
    return {
        "sources": {name: digest(safe_project_path(root, name)) for name in sorted(files)},
        "templates": {name: digest(templates / name) for name in sorted(resources)},
    }


def project_hashes(root: Path, names) -> dict:
    return {name: digest(safe_project_path(root, name)) for name in sorted(names)}


def authoring_inputs(root: Path) -> dict:
    files = (
        "analysis/effective-requirements.json", "analysis/scoring-outline.json",
        "analysis/effective-diff-pending.json",
        "data/engineering_facts.json", "data/content_blocks.json", "data/units.json",
        "data/requirements.json", "data/evidence.json", "data/sources.json",
        "data/criteria.json", "data/scoring_rules.json",
    )
    files += ("data/authoring.json", "analysis/authoring-result.json", "analysis/authoring-base.json")
    plan = safe_project_path(root, "analysis/authoring-result.json")
    if plan.is_file():
        files += tuple(json.loads(plan.read_bytes())["register"]["inputs"])
    return {name: digest(safe_project_path(root, name)) if (root / name).is_file() else None
            for name in files}


def changed_inputs(root: Path, config: dict, recorded: object) -> list[str]:
    if not isinstance(recorded, dict) or type(recorded.get("version")) is not int or recorded["version"] != 1:
        return ["build_inputs"]
    deps = recorded.get("compiler")
    if not isinstance(deps, dict) or "typesetting/document/main.typ" not in deps:
        return ["compiler"]
    current = source_inputs(root, config)
    current["authoring"] = authoring_inputs(root)
    current["compiler"] = project_hashes(root, deps)
    changed = []
    for group, actual in current.items():
        expected = recorded.get(group)
        if not isinstance(expected, dict):
            return [group]
        changed.extend(name for name in actual.keys() | expected.keys()
                       if actual.get(name) != expected.get(name))
    return sorted(changed)
