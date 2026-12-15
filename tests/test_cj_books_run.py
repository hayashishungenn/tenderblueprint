"""S74 驱动合成测试：临时 Markdown → 批次发布 → 复跑幂等。"""
import json
from pathlib import Path

import pytest

pytest.importorskip("yaml")

from scripts.cj_books_run import collect_markdown_books, run_pipeline


def _write_book(root: Path, rel: str, pages: int = 2) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    chunks = []
    for p in range(1, pages + 1):
        chunks.append(
            f"<!-- pdf-page: {p} -->\n"
            f"# 第{p}章 合成章\n"
            "必须按顺序检查，先基层处理，然后验收。注意不得在禁用条件下施工。\n"
            "所谓合成术语，是指示例定义。\n"
        )
    path.write_text("\n".join(chunks), encoding="utf-8")


def test_collect_and_pipeline_publish(tmp_path: Path):
    md_root = tmp_path / "books-md"
    for root, n in (("b01", 2), ("b02", 1)):
        for i in range(n):
            _write_book(md_root, f"{root}/book{i}.md", pages=2)
    books, pages = collect_markdown_books(md_root)
    assert len(books) == 3 and len(pages) == 6
    assert all(b["contiguous"] for b in books)

    out = tmp_path / "out"
    result = run_pipeline(markdown_root=md_root, out_root=out, batch="syn-001", base=tmp_path / "empty-base")
    assert result["books"] == 3 and result["pages"] == 6
    assert result["status"] == "published_local"
    assert result["candidate_counts"]["framework"] > 0
    manifest = json.loads((out / "syn-001" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["batch"] == "syn-001"
    assert "no_verified_candidates" in manifest["gaps"]


def test_pipeline_rerun_idempotent(tmp_path: Path):
    md_root = tmp_path / "books-md"
    _write_book(md_root, "b01/book0.md", pages=1)
    out = tmp_path / "out"
    first = run_pipeline(markdown_root=md_root, out_root=out, batch="syn-002", base=tmp_path / "empty-base")
    second = run_pipeline(markdown_root=md_root, out_root=out, batch="syn-002", base=tmp_path / "empty-base")
    assert first["candidate_counts"] == second["candidate_counts"]
    assert first["decision_counts"] == second["decision_counts"]
