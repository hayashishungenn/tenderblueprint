"""S40 检查图册的旧卡、扩展字段和跨页回归。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from pypdf import PdfReader


@pytest.fixture
def compile_cards(tmp_path):
    if not shutil.which("typst"):
        pytest.skip("需要 Typst")
    fonts = subprocess.check_output(["typst", "fonts"]).decode("utf-8")
    if not any(f in fonts for f in ("SimHei", "Microsoft YaHei", "Noto Sans SC", "Source Han Sans")):
        pytest.skip("需要中文字体")
    template = Path(__file__).resolve().parents[1] / "scripts" / "private_checks.typ"
    shutil.copyfile(template, tmp_path / "main.typ")

    def run(cards):
        (tmp_path / "cards.json").write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
        return subprocess.run(
            ["typst", "compile", "main.typ"], cwd=tmp_path, capture_output=True, encoding="utf-8"
        )

    return run


OLD = {
    "title": "交接检查", "body": "核对记录并交接。", "when": "进入交接阶段",
    "fields": "检查部位、记录编号、施工班组", "avoid": "按本项目要求填写。",
}
NEW = dict(
    OLD, title="试验段现场质量复核与隐蔽部位交接的跨专业检查及记录移交工作要求",
    body=("按部位核对工序记录并登记复查结果。" * 7)[:105],
    fields=OLD["fields"] + "、验收日期", steps="检查→登记→复核", checks="核查编号与工序",
    exceptions="退回补录，完成后再次复核", figure="拟附交接图 #image(123)",
)


def test_mixed_cards_each_have_one_page(compile_cards, tmp_path):
    assert len(NEW["body"]) == 105
    cards = [OLD, NEW, dict(OLD, checks="登记结论"), OLD]
    run = compile_cards(cards)
    assert run.returncode == 0, run.stderr
    pages = PdfReader(tmp_path / "main.pdf").pages
    assert len(pages) == len(cards)
    texts = ["".join(p.extract_text().split()) for p in pages]
    for page, card in zip(texts, cards):
        assert card["title"] in page and card["body"] in page
    for key in ("steps", "checks", "exceptions", "figure"):
        assert NEW[key].replace(" ", "") in texts[1]
    assert "验收日期" in texts[1]
    assert "待补图" in texts[1] and "待补图尚未指定配图" in texts[2]
    assert "登记结论" in texts[2]
    assert "待补图" not in texts[0]


def test_oversize_card_does_not_silently_overflow(compile_cards):
    run = compile_cards([dict(NEW, checks="检查事项" * 400)])
    assert run.returncode != 0
    assert "检查页内容过长" in run.stderr
