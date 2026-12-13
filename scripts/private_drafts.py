"""从已定位的编制卡生成双模式私有草稿，始终使用模拟要求。"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

from pypdf import PdfReader

from tenderblueprint.distill.compose import compose_modules
from tenderblueprint.distill.private_modules import build_modules


def select(modules, titles):
    by_title = {m["title"]: m for m in modules}
    if not modules or len(by_title) != len(modules) or len(set(titles)) != len(titles):
        raise ValueError("章节为空或标题重复")
    if set(titles) - by_title.keys():
        raise ValueError("存在未登记的章节标题")
    return [by_title[t] for t in titles] if titles else modules


def draft_request(modules):
    chapters, requirements, conditions = [], [], []
    for index, m in enumerate(modules, 1):
        key = f"DEMO-{index:02d}"
        chapters.append({"title": m["title"], "req_ids": [key]})
        requirements.append({
            "req_id": key, "title": m["title"], "module_ids": [m["module_id"]],
            "text": f"说明{m['title']}的适用范围、施工安排及复核事项。",
            "mandatory": True,
        })
        conditions.extend(m["requires"])
    return {
        "mode": "both", "synthetic": True, "draft_workspace": True,
        "tender": {"title": "施工专项方案 · 编制草稿" if len(modules) > 1 else modules[0]["title"]+" · 编制草稿",
                   "subtitle": "模拟要求选材 · 项目参数待核 · 仅供内部使用", "bid_mode": "anonymous"},
        "chapters": chapters, "requirements": requirements,
        "conditions": list(dict.fromkeys(conditions)), "parameters": {},
    }


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def make_draft(root, name, titles=(), *, edited=False, group=None):
    root = Path(root).resolve(strict=True)
    if not name or not all(x.isalnum() or x in "-_" for x in name):
        raise ValueError("请给本批次指定新的目录名")
    cards_path = root / ("专项方案改写.json" if edited else "专项编制卡.json")
    if group:
        if group not in ("civil","decor","mep","manage","other") or edited:
            raise ValueError("专业组与改写模式冲突或组名无效")
        cards_path = root / "s40" / (group+".json")
    snapshot = cards_path.read_bytes()
    modules, texts, refs = build_modules(cards_path, root / "施工素材.sqlite")
    chosen = select(modules, titles)
    request = draft_request(chosen)
    keys = {m["module_id"] for m in chosen}
    if snapshot != cards_path.read_bytes():
        raise ValueError("编制卡有变化，请重新生成")
    dest = root / name
    dest.mkdir(exist_ok=False)
    write(dest / "模拟要求.json", request)
    write(dest / "内部来源.json", [r for r in refs if r["module_id"] in keys])
    report = compose_modules(request, chosen, {k: texts[k] for k in keys},
                             dest / "双模式", compile_pdf=True)
    if set(report["selected"]) != keys:
        raise ValueError("入选章节与请求不一致")
    # 检查图册只取本次已绑定计划，不重读原卡；外部卡片变化不影响已生成页。
    from tenderblueprint.typesetting.delivery import build_check_album_pages

    check_pages = build_check_album_pages({
        "chapters": report["chapters"],
        "basis_version": "draft",
    })
    chart = dest / "检查图册"
    chart.mkdir()
    write(chart / "cards.json", [
        {
            "title": page["title"],
            "when": "本批次已绑定正文（内部草稿）",
            "body": "\n".join(page.get("items") or []),
            "fields": "正文块、检查记录",
            "avoid": "以内部缺口清单和复核记录为准",
        }
        for page in check_pages
    ])
    shutil.copyfile(Path(__file__).with_name("private_checks.typ"), chart / "main.typ")
    subprocess.run(["typst","compile","main.typ"],cwd=chart,check=True)
    pdf_pages = PdfReader(chart / "main.pdf").pages
    expected_titles = [page["title"] for page in check_pages]
    if len(pdf_pages) != len(expected_titles) or any(
        "".join(title.split()) not in "".join(page.extract_text().split())
        for page, title in zip(pdf_pages, expected_titles)
    ):
        raise ValueError("检查图册与已绑定计划顺序或页数不符")
    result = {"check_pages": len(pdf_pages), "draft_only": True, "approved": False, "modules": len(keys),
              "pending": report["summary"]["pending_parameters"],
              "pages": report["coverage"]["page_limit"]["pages_by_mode"]}
    write(dest / "编制记录.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("name")
    parser.add_argument("--chapter", action="append", default=[])
    parser.add_argument("--edited", action="store_true", help="使用本机专项方案改写.json")
    parser.add_argument("--group",choices=["civil","decor","mep","manage","other"])
    args = parser.parse_args()
    print(json.dumps(make_draft(args.root, args.name, args.chapter, edited=args.edited, group=args.group), ensure_ascii=False))
