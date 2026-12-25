import pytest

from tenderblueprint.distill.compose import plan_composition, _public_coverage, ComposeError
from tenderblueprint.quality.export import export_project, ExportError
from tenderblueprint.requirements.effective import PENDING_REL
from tenderblueprint.standards.integration import formal_check
from tests.test_s42_review_regressions import _module, _request
from tests.test_s47_export import make_document_project, write_json


def sample(code="GB 55030-2022"):
    topics = ["屋面防水"]
    request = _request("屋面防水必须采用卷材。", topics)
    request["standards_profile"] = dict(region="江苏", decision_date="2026-12-12",
                                        disciplines=["防水"], last_checked_at="2026-12-13")
    module, texts = _module("roof", topics, "屋面采用卷材防水施工。")
    module["blocks"][0].update(standard_code=code, clause_no="5.0.8")
    return request, [module], {"roof": texts}


def test_revoked_clause_in_rendered_block():
    plan = plan_composition(*sample("GB 50300-2013"))
    assert plan["standards"]["blocks"][0]["block_id"] == "roof/b01"
    assert not plan["standards"]["passed"] and not plan["layers"]["content_ready"]


def test_selection_rejects_missing_profile():
    req, modules, texts = sample()
    req.pop("standards_profile")
    req["standard_blocks"] = [{"code": "GB 55030-2022"}]
    with pytest.raises(ComposeError, match="标准"):
        plan_composition(req, modules, texts)


@pytest.mark.parametrize("change", [{"standard_code": ""}, {"value": 999, "unit": "mm"}])
def test_incomplete_or_unverified_reference(change):
    req, modules, texts = sample()
    modules[0]["blocks"][0].update(change)
    plan = plan_composition(req, modules, texts)
    assert not plan["standards"]["passed"]


def test_export_rechecks_standard_digest(tmp_path):
    root = make_document_project(tmp_path)
    coverage = _public_coverage(plan_composition(*sample()))
    path = root / "internal/coverage.json"
    write_json(path, coverage)
    formal_check(root)
    coverage["standards"]["profile"]["decision_date"] = "2026-12-11"
    write_json(path, coverage)
    with pytest.raises(ExportError) as exc:
        export_project(root)
    assert exc.value.code == "standards_blocked"


def test_pending_invalidates_old_review(tmp_path):
    root = make_document_project(tmp_path)
    write_json(root / PENDING_REL, {})
    with pytest.raises(ExportError) as exc:
        export_project(root)
    assert exc.value.code == "addendum_pending"
