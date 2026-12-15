"""S48 能力探测、入口守卫与 Skill 手册状态测试。"""

import importlib.util
import json
from pathlib import Path

import pytest

from tenderblueprint.skill.capability import (
    SkillEntryError,
    find_private_leaks,
    guard_entry,
    locate_resources,
    mark_demo_entry,
    probe_capabilities,
    probe_private_library,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_locate_resources_packaged_or_source_but_available():
    resources = locate_resources()
    for name in ("templates", "schemas", "skills"):
        assert resources[name]["available"] is True, name
        assert resources[name]["origin"] in ("packaged", "source")


def test_probe_missing_private_library_template_still_usable(tmp_path):
    probe = probe_capabilities(tmp_path / "no-such-library")
    assert probe["private_library"]["status"] == "missing"
    assert probe["private_library"]["read_only"] is True
    assert probe["template_usable_without_private"] is True
    assert "private_library:missing" in probe["missing_resources"]


def test_low_load_defaults_no_ocr_gpu_model_or_download():
    low = probe_capabilities()["low_load"]
    assert low == {
        "ocr_enabled": False,
        "gpu_required": False,
        "local_model_loaded": False,
        "external_upload": False,
        "silent_download": False,
        "network_required": False,
    }


def test_probe_private_library_not_configured_and_unreadable(tmp_path):
    assert probe_private_library(None)["status"] == "not_configured"
    a_file = tmp_path / "file.txt"
    a_file.write_text("x", encoding="utf-8")
    assert probe_private_library(a_file)["status"] == "unreadable"


def test_demo_entry_must_be_explicitly_marked():
    with pytest.raises(SkillEntryError) as exc:
        guard_entry({"entry_kind": "demo", "requirements": []})
    assert exc.value.code == "demo_not_marked"
    result = guard_entry(mark_demo_entry({"requirements": []}))
    assert result["entry_kind"] == "demo"
    assert result["formal_ready"] is False


def test_real_entry_rejects_reverse_constructed_requirements():
    bad = {"requirements": [{"id": "R1", "origin": "candidate_modules"}]}
    with pytest.raises(SkillEntryError) as exc:
        guard_entry(bad)
    assert exc.value.code == "forbidden_reverse_construction"
    with pytest.raises(SkillEntryError) as exc2:
        guard_entry({"synthetic": True, "requirements": []})
    assert exc2.value.code == "real_entry_cannot_use_demo"
    assert guard_entry({"requirements": [{"id": "R1", "origin": "tender_file"}]})["entry_kind"] == "real"


@pytest.mark.parametrize("private_root", ["C:/Users/fixture", "/home/fixture"])
def test_find_private_leaks_detects_absolute_paths_and_markers(private_root):
    leaks = find_private_leaks(
        ["正常正文", f"见 {private_root}/私有/xxx.md", "内部专用段落"],
        private_paths=[private_root],
    )
    codes = {item["code"] for item in leaks}
    assert "abs_path_leak" in codes
    assert "private_marker_leak" in codes
    assert find_private_leaks(["本章为合成示例。"]) == []


def test_thin_entry_script_parse_route_probe(capfd, monkeypatch):
    # S61.2：intent 入口 exec 模式经子进程转发，输出在 fd 层捕获（capfd）；
    # 强制 import 标记避免测试进程内再选 exec 造成额外子进程抖动时亦可工作。
    monkeypatch.setenv("TENDERBLUEPRINT_FORCE_IMPORT", "1")
    script = REPO_ROOT / "skills" / "tenderblueprint" / "scripts" / "s48_entry.py"
    spec = importlib.util.spec_from_file_location("s48_entry_under_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["parse", "做江苏项目的A4技术标，同时给我一套图册。"]) == 0
    parsed = json.loads(capfd.readouterr().out)
    assert parsed["location"] == "江苏"
    assert parsed["output_modes"] == ["document", "visual"]
    assert module.main(["route", "只要纯模板"]) == 0
    routed = json.loads(capfd.readouterr().out)
    assert routed["routing"]["route"] == "pure_template"
    assert module.main(["probe"]) == 0
    probed = json.loads(capfd.readouterr().out)
    assert probed["low_load"]["ocr_enabled"] is False


def test_skill_md_s48_routing_and_manual_status():
    text = (REPO_ROOT / "skills" / "tenderblueprint" / "SKILL.md").read_text(encoding="utf-8")
    assert "一句话调用" in text
    assert "references/core/routing-and-state.md" in text
    assert "tenderblueprint.skill" in text
    assert "后续批次落盘内容" not in text
    ref = (
        REPO_ROOT / "skills" / "tenderblueprint" / "references" / "core" / "routing-and-state.md"
    ).read_text(encoding="utf-8")
    assert "guard_entry" in ref
    assert "forbidden_reverse_construction" in ref
