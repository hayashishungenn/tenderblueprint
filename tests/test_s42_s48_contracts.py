"""S42–S48 共享契约常量与状态字典的冒烟测试。"""

from __future__ import annotations

from tenderblueprint import contracts


def test_status_dictionaries_are_closed_and_unique() -> None:
    for values in (
        contracts.REQUIREMENT_CLASSES,
        contracts.OBLIGATIONS,
        contracts.ADJUDICATION_STATUSES,
        contracts.COVERAGE_LAYERS,
        contracts.STANDARD_EVENT_TYPES,
        contracts.STANDARD_DECISION_STATUSES,
        contracts.STANDARD_CHECK_STAGES,
        contracts.REUSE_CANDIDATE_KINDS,
        contracts.REVIEW_STATUSES,
    ):
        assert values
        assert len(set(values)) == len(values)


def test_stable_id_is_reproducible_and_ignores_surrounding_space() -> None:
    first = contracts.stable_id("REQ", "T01", " 3.2.1 ")
    second = contracts.stable_id("REQ", "T01", "3.2.1")
    assert first == second
    assert first.startswith("REQ-")
    assert contracts.stable_id("REQ", "T01", "3.2.1") != contracts.stable_id("REQ", "T02", "3.2.1")


def test_coverage_layers_keep_release_false_for_draft() -> None:
    layers = contracts.coverage_layers(structural=True, content=True)
    assert layers == {
        "structural_coverage": True,
        "content_ready": True,
        "release_ready": False,
    }
    assert contracts.coverage_layers(structural=True, content=True, release=True)["release_ready"] is True
    assert contracts.coverage_layers(structural=True, content=False, release=True)["release_ready"] is False


def test_format_versions_cover_new_reports() -> None:
    assert contracts.FORMAT_VERSIONS["composition_coverage"] == "1.1"
    for key in (
        "project_snapshot",
        "effective_requirements",
        "standards_records",
        "retrieval_index",
        "plan_quality",
        "delivery_manifest",
    ):
        assert contracts.FORMAT_VERSIONS[key] == "1.0"
