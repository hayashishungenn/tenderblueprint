"""从已定位的编制卡生成双模式私有草稿，始终使用模拟要求。"""
import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from pypdf import PdfReader

from tenderblueprint.distill.compose import compose_modules
from tenderblueprint.distill.private_modules import bound_check_card, build_modules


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

    # 双模式正文只渲染一次重复块，逐章检查仍要复用相同的绑定内容。
    by_req = {r["req_id"]: r["blocks"] for r in report["coverage"]["requirements"]}
    chapters = []
    for chapter in report["chapters"]:
        blocks = [
            {**b, "text": report["bound_blocks"][b["qualified_id"]]}
            for rid in chapter["req_ids"] for b in by_req[rid]
        ]
        chapters.append({**chapter, "render_blocks": blocks})
    digest = hashlib.sha256(json.dumps(chapters, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    check_pages = build_check_album_pages({"chapters": chapters, "basis_version": digest})
    check_cards = [bound_check_card(page) for page in check_pages]
    if len(check_cards) != len(chosen):
        raise ValueError("检查图册与入选章节数量不符")
    chart = dest / "检查图册"
    chart.mkdir()
    write(chart / "cards.json", check_cards)
    shutil.copyfile(Path(__file__).with_name("private_checks.typ"), chart / "main.typ")
    subprocess.run(["typst","compile","main.typ"],cwd=chart,check=True)
    pdf_pages = PdfReader(chart / "main.pdf").pages
    if len(pdf_pages) != len(check_cards):
        raise ValueError("检查图册与已绑定计划页数不符")
    for page, card in zip(pdf_pages, check_cards):
        text = "".join(page.extract_text().split())
        for key in ("title", "body", "when", "avoid", "steps", "checks", "exceptions", "figure"):
            value = card.get(key, "")
            if key == "steps":
                value = value.replace("->", "→")
            if "".join(value.split()) not in text:
                raise ValueError(f"检查图册与已绑定计划内容不符，字段 {key}")
    result = {"basis_version": digest, "check_pages": len(pdf_pages), "draft_only": True, "approved": False, "modules": len(keys),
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
