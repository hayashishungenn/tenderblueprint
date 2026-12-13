"""R13 合成卡逐字段变更，检查双模式及同源检查手册。"""

import json
import shutil
import subprocess

import pytest
from pypdf import PdfReader

from scripts.private_drafts import make_draft
from tests.test_private_modules import _build, sample  # noqa: F401


DETAILS = {
    "steps": "定位→复测",
    "checks": "核对标记",
    "exceptions": "缺失时重新放线",
    "figure": "分区交接示意图",
}


@pytest.mark.parametrize("key", DETAILS)
def test_detail_changes_projection_and_digest(sample, key):
    src, db, card = sample
    card.update(DETAILS)
    modules, before, sources = _build(src, db, card)
    card[key] = "修订后内容"
    changed, after, new_sources = _build(src, db, card)
    mid = modules[0]["module_id"]
    assert mid == changed[0]["module_id"]
    assert sources[0]["blocks_sha256"] != new_sources[0]["blocks_sha256"]
    assert sources[0]["refs"] == new_sources[0]["refs"]
    assert DETAILS[key] in "".join(before[mid].values())
    assert DETAILS[key] not in "".join(after[mid].values())
    assert card[key] in "".join(after[mid].values())


def test_three_pdfs_keep_details_and_shared_blocks(sample):
    if not shutil.which("typst"):
        pytest.skip("需要 Typst")
    fonts = subprocess.check_output(["typst", "fonts"]).decode("utf-8")
    if not any(f in fonts for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC")) or not any(
        f in fonts for f in ("SimHei", "Noto Sans SC", "Source Han Sans")
    ):
        pytest.skip("需要中文字体")
    src, db, card = sample
    root = src.parent
    db.rename(root / "施工素材.sqlite")
    cards = [dict(card, **DETAILS), dict(card, **DETAILS, title="第二分区交接")]
    cards[1]["checks"] = "复验临时标记"
    (root / "专项编制卡.json").write_text(json.dumps(cards), encoding="utf-8")
    result = make_draft(root, "合成样稿")
    dest = root / "合成样稿"
    rows = json.loads((dest / "检查图册/cards.json").read_text(encoding="utf-8"))
    assert result["check_pages"] == len(rows) == 2
    for row, source in zip(rows, cards):
        assert row["basis_version"] == result["basis_version"]
        assert len(row["block_ids"]) == 3
        assert all(row[k] == source[k] for k in DETAILS)
    for path in ("双模式/source/document", "双模式/source/visual", "检查图册"):
        pdf = PdfReader(dest / path / "main.pdf")
        text = "".join("".join(p.extract_text() for p in pdf.pages).split())
        for value in (*DETAILS.values(), cards[1]["checks"]):
            assert value in text
        assert "opaque-source" not in text
