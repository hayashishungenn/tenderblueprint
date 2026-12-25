"""C4/C5/C15：计算书渲染（含 Typst 注入反例）、Schema、CLI calc 子命令与批量。"""
import json

import pytest

from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation, run_calculation_batch
from tenderblueprint.engineering.calc.report import render_calc_markdown, render_calc_typst
from tenderblueprint.schema import validate_document

PARAMS = {"section_spec": "I20a", "span_m": 4, "uniform_load_kN_m": 10, "point_load_kN": 0, "axial_load_kN": 0}


def test_registry_93_and_disciplines():
    rows = list_calculators()
    assert len(rows) == 168
    # C15：rebar.* 7 个与 structural.* 共用 structural 学科；C16–C20 新增 structural 19 个 + 其余 3 个
    assert len(list_calculators(discipline="structural")) == 43
    discs = {r["discipline"] for r in rows}
    assert {"safety", "structural", "hvac", "electrical", "plumbing", "power", "automation", "architectural"} <= discs
    assert len(list_calculators(discipline="safety")) == 71


def test_result_schema_and_render():
    r = run_calculation("structural.steel_member", PARAMS)
    assert validate_document(r.to_dict(), "engineering_calc_result") == []
    md = render_calc_markdown(r)
    assert "计算书" in md and "验算结果表" in md
    typ = render_calc_typst(r)
    assert "#table" in typ


def test_typst_injection_escaped():
    # 注入面：标题/参数含 Typst 控制字符时不得原样进入代码位置
    r = run_calculation("structural.steel_member", PARAMS)
    d = r.to_dict()
    d["title"] = "evil #sys.exec(\"calc\") $x$ [a] {b} //c"
    evil_md = render_calc_markdown(d)
    assert "#sys.exec" in evil_md  # Markdown 仅作纯文本嵌入表格引用块（| 已转义），不执行
    typ = render_calc_typst(d)
    # 标题经 escape_typst_literal 后 # 须转义为 \#
    assert "\\#sys" in typ
    assert "#sys.exec" not in typ.replace("\\#sys", "")


def test_batch_mixed():
    out = run_calculation_batch([
        {"calc_id": "structural.steel_member", "params": PARAMS},
        {"calc_id": "不存在.calc", "params": {}},
    ])
    assert out[0]["passed"] is True
    assert out[1]["ok"] is False


def test_cli_calc_list_and_run(tmp_path, capsys):
    from tenderblueprint.cli import main
    assert main(["calc", "--list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 168
    assert main(["calc", "--sections", "--family", "I-beam", "--json"]) == 0
    secs = json.loads(capsys.readouterr().out)
    assert secs["count"] >= 10
    assert main(["calc", "--taxonomy", "--hazardous", "--json"]) == 0
    tax = json.loads(capsys.readouterr().out)
    assert tax["count"] >= 8
    pfile = tmp_path / "params.json"
    pfile.write_text(json.dumps(PARAMS), encoding="utf-8")
    outj, outm, outt = tmp_path / "r.json", tmp_path / "r.md", tmp_path / "r.typ"
    assert main(["calc", "--id", "structural.steel_member", "--input", str(pfile),
                 "--out-json", str(outj), "--out-md", str(outm), "--out-typ", str(outt), "--json"]) == 0
    assert json.loads(outj.read_text(encoding="utf-8"))["passed"] is True
    assert "计算书" in outm.read_text(encoding="utf-8")
    assert "#table" in outt.read_text(encoding="utf-8")


def test_cli_calc_bad_input(tmp_path, capsys):
    from tenderblueprint.cli import main
    pfile = tmp_path / "bad.json"
    pfile.write_text(json.dumps({"section_spec": "I20a", "span_m": float("nan")}), encoding="utf-8")
    assert main(["calc", "--id", "structural.steel_member", "--input", str(pfile), "--json"]) == 1
    out = capsys.readouterr().out
    assert "non_finite_param" in out


def test_typst_numeric_cell_injection_and_multiline_title():
    r = run_calculation("structural.steel_member", PARAMS)
    d = r.to_dict()
    d["title"] = "标题注入\n#sys.exec(\"x\") $y$"
    d["checks"][0]["actual"] = "#evil"
    d["checks"][0]["name"] = "项] #sys.exec(\"z\") ["
    typ = render_calc_typst(d)
    assert "#sys.exec" not in typ.replace("\\#sys", "")
    assert "\\#sys" in typ
    # 多行标题已折叠：标题行不得含裸机外 #sys
    title_line = [ln for ln in typ.splitlines() if ln.startswith("==")][0]
    assert "\n#sys" not in typ
    assert title_line.count("==") == 1


def test_fmt_nonfinite_renders_explicit_failure_not_crash():
    r = run_calculation("structural.steel_member", PARAMS)
    d = r.to_dict()
    d["checks"][0]["actual"] = float("inf")
    typ = render_calc_typst(d)
    md = render_calc_markdown(d)
    assert "∞（非有限/失效，待核）" in typ
    assert "∞（非有限/失效，待核）" in md
    r2 = run_calculation("structural.steel_member", PARAMS)
    d2 = r2.to_dict()
    d2["checks"][0]["actual"] = float("nan")
    assert "NaN（非有限/失效，待核）" in render_calc_markdown(d2)
