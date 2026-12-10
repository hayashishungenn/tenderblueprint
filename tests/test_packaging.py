"""资源定位与 wheel 打包配置测试（T06）。"""

from __future__ import annotations

import tomllib
from pathlib import Path

from tenderblueprint.resources import resource_root
from tenderblueprint.schema import SCHEMA_ROOT, load_schema


def test_schema_and_template_resources_exist() -> None:
    assert SCHEMA_ROOT.is_dir()
    assert (SCHEMA_ROOT / "document-config.schema.json").is_file()
    assert load_schema("document_config")["title"] == "Document Build Config"
    templates = resource_root("templates")
    assert (templates / "document" / "base.typ").is_file()
    assert (templates / "document" / "profiles" / "traditional.json").is_file()
    assert (templates / "visual" / "base.typ").is_file()
    assert (templates / "visual" / "themes" / "engineering.typ").is_file()


def test_wheel_force_includes_runtime_resources() -> None:
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    forced = data["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert forced["schemas"] == "tenderblueprint/schemas"
    assert forced["templates"] == "tenderblueprint/templates"
    assert forced["skills"] == "tenderblueprint/skills"
    assert forced["scripts/install.py"] == "tenderblueprint/scripts/install.py"
