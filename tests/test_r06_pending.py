"""待审补遗期间，两种评分入口均须阻断，保留原审核材料。"""

import pytest

from tenderblueprint.evaluation.report import EvaluationError, build_scoring_report
from tenderblueprint.requirements.effective import (
    PENDING_REL,
    build_effective_report_from_project,
    prepare_addendum_replay,
    reject_addendum_replay,
)
from tests.test_s43_fixture import make_project, write_addendum_batch1


@pytest.mark.parametrize("options", [{}, {"use_effective": True}])
def test_pending_replay_blocks_scoring_until_rejection(tmp_path, options):
    root = make_project(tmp_path)
    build_effective_report_from_project(root)
    previous = build_scoring_report(root, **options)
    assert previous["criteria"]["crit-scheme"]["max_score"] == 10
    report = root / "review/scoring-report.json"
    before = report.read_bytes()
    prepared = prepare_addendum_replay(root, [write_addendum_batch1(root)])
    with pytest.raises(EvaluationError) as exc:
        build_scoring_report(root, **options)
    assert exc.value.code == "addendum_pending"
    assert report.read_bytes() == before
    reject_addendum_replay(root, prepared)
    assert build_scoring_report(root, **options)["criteria"]["crit-scheme"]["max_score"] == 10


def test_invalid_pending_marker_is_not_treated_as_absent(tmp_path):
    root = make_project(tmp_path)
    (root / PENDING_REL).write_text("{", encoding="utf-8")
    with pytest.raises(EvaluationError) as exc:
        build_scoring_report(root)
    assert exc.value.code == "addendum_pending"
    assert not (root / "review/scoring-report.json").exists()
