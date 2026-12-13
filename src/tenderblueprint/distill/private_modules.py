"""S34 私有编制卡转 S26 内存草稿。只读核对出处，不写正式模块工作区。"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

_REF_KEYS = ("group", "id", "source", "locator")
_CARD_KEYS = ("title", "when", "body", "fields", "avoid")
_DETAILS = {
    "steps": ("method", "施工顺序"),
    "checks": ("checks", "检查要点"),
    "exceptions": ("checks", "异常处理"),
    "figure": ("scope", "待补图"),
}
_PRIVATE = re.compile(
    r"[a-zA-Z]:[\\/]|\\\\|https?://|(?:^|\s)/(?:home|Users|mnt)/|"
    r"身份证|统一社会信用代码|法定代表人|投标人名称|有限公司|\d{11,}|"
    r"[\w.+-]+@[\w.-]+|\{\{|\}\}|[\x00-\x1f]"
)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _strings(data: dict, keys: tuple[str, ...]) -> bool:
    return isinstance(data, dict) and all(
        isinstance(data.get(key), str) and data[key].strip() for key in keys
    )


def _verify_refs(cards: list[dict], db_path: Path) -> dict[tuple[str, ...], str]:
    # 同一个片段可能命中多个主题，接受相同定位和正文重复，不接受一条定位指向两段正文。
    wanted = {
        tuple(ref[k] for k in _REF_KEYS) for card in cards for ref in card["refs"]
    }
    ids = sorted({key[1] for key in wanted})
    hashes: dict[tuple[str, ...], str] = {}
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        for start in range(0, len(ids), 500):
            batch = ids[start:start + 500]
            slots = ",".join("?" for _ in batch)
            rows = db.execute(
                "SELECT r.origin, r.refid, r.source, r.loc, r.k, m.body "
                "FROM ref AS r LEFT JOIN material AS m ON m.k = r.k "
                f"WHERE r.refid IN ({slots})", batch,
            )
            for *parts, key, body in rows:
                identity = tuple(parts)
                if identity not in wanted:
                    continue
                if not isinstance(body, str) or not body.strip():
                    raise ValueError("引用对应的素材正文缺失")
                # 私有素材库以去空白正文 SHA-256 前 24 位作索引键。
                if _digest(re.sub(r"\s+", "", body))[:24] != key:
                    raise ValueError("素材正文与索引摘要不一致")
                digest = _digest(body)
                if hashes.setdefault(identity, digest) != digest:
                    raise ValueError("相同来源定位指向不同正文")
    if hashes.keys() != wanted:
        raise ValueError("引用的分组、条目、来源或定位与素材库不符")
    return hashes


def bound_check_card(page: dict) -> dict:
    """从已绑定的三个正文块还原检查页，卡片原字段已在入口拒绝换行。"""
    ids = page["block_ids"]
    if len(ids) != 3 or len(page["items"]) != 3:
        raise ValueError("检查页缺少已绑定的正文块")
    if [qid.rsplit("/", 1)[-1] for qid in ids] != ["method", "checks", "scope"]:
        raise ValueError("检查页正文块顺序错误")
    method, checks, scope = (item.split("\n") for item in page["items"])
    if (not checks[0].startswith("项目核对　") or len(scope) < 2
            or not scope[0].startswith("适用条件　") or not scope[1].startswith("复核提醒　")):
        raise ValueError("检查页项目核对或适用条件信息缺失")
    card = {
        "title": page["title"], "body": method[0],
        "fields": checks[0].removeprefix("项目核对　"),
        "when": scope[0].removeprefix("适用条件　"),
        "avoid": scope[1].removeprefix("复核提醒　"),
        "block_ids": ids, "basis_version": page["basis_version"],
    }
    names = {label: key for key, (_, label) in _DETAILS.items()}
    for line in method[1:] + checks[1:] + scope[2:]:
        label, _, value = line.partition("　")
        if label not in names or not value or names[label] in card:
            raise ValueError("检查页扩展字段无效")
        card[names[label]] = value
    return card


def build_modules(
    cards_path: str | Path, db_path: str | Path
) -> tuple[list[dict], dict[str, dict[str, str]], list[dict]]:
    """按卡片顺序生成 compose_modules 的前两项输入和单独保存的私有出处。

    卡片正文是人工整理的改写。匹配来源与摘要不代表原句含义、设计条件或
    规范已获审核。仅限本机草稿，缺项目事实时由 S26 生成中文待核提示。
    """
    cards = json.loads(Path(cards_path).read_text(encoding="utf-8"))
    if not isinstance(cards, list) or not cards:
        raise ValueError("需要非空的编制卡列表")
    for n, card in enumerate(cards, 1):
        if not _strings(card, _CARD_KEYS):
            raise ValueError(f"第 {n} 张编制卡的必需文字缺失")
        if card.get("status") != "pending_review" or card.get("allow_auto_insert") is not False:
            raise ValueError(f"第 {n} 张编制卡缺少待审与禁用自动入稿标记")
        extra = tuple(k for k in _DETAILS if k in card)
        if not _strings(card, extra) or any(_PRIVATE.search(card[k]) for k in _CARD_KEYS + extra):
            raise ValueError(f"第 {n} 张编制卡含私有标识、控制字符或未声明的变量")
        refs = card.get("refs")
        if not isinstance(refs, list) or not refs or not all(_strings(r, _REF_KEYS) for r in refs):
            raise ValueError(f"第 {n} 张编制卡缺少完整出处")
        if len({tuple(r[k] for k in _REF_KEYS) for r in refs}) != len(refs):
            raise ValueError(f"第 {n} 张编制卡的引用重复")
    hashes = _verify_refs(cards, Path(db_path))
    modules, texts, provenance = [], {}, []
    for n, card in enumerate(cards, 1):
        title = card["title"].strip()
        mid = "draft-" + _digest(title)[:12]
        if mid in texts:
            raise ValueError(f"第 {n} 张编制卡的标题重复")
        labels = [s.strip() for s in card["fields"].split("、")]
        if not all(labels) or len(set(labels)) != len(labels):
            raise ValueError(f"第 {n} 张编制卡的项目字段为空或重复")
        params = [
            {
                "key": "p" + _digest(mid + "/" + label)[:12],
                "label": label, "type": "text", "required": True,
                "source": "manual", "missing": "pending",
            }
            for label in labels
        ]
        when = card["when"].strip()
        texts[mid] = {
            "method": card["body"].strip(),
            "checks": "项目核对　" + "、".join("{{" + p["key"] + "}}" for p in params),
            "scope": "适用条件　" + when.rstrip("。") + "。\n复核提醒　" + card["avoid"].strip(),
        }
        for key, (block, label) in _DETAILS.items():
            if key in card:
                texts[mid][block] += f"\n{label}　{card[key].strip()}"
        modules.append({
            "module_id": mid, "title": title,
            "topics": list(dict.fromkeys([title.split("·")[0], title])),
            "requires": [when], "excludes": [], "parameters": params, "checks": labels,
            # 这是 S26 选材器的内存投影。pending 块和未审核状态阻断正式入库。
            "status": "reusable", "draft_only": True, "allow_auto_insert": False,
            "review_status": "pending_review",
            "review": {"status": "unreviewed", "draft_material_only": True},
            "blocks": [{"id": bid, "origin": "pending"} for bid in texts[mid]],
            "visual": {"blocks": list(texts[mid])},
        })
        provenance.append({
            "module_id": mid, "title": title, "status": "pending_review",
            "allow_auto_insert": False, "origin": "edited",
            "body_sha256": _digest(texts[mid]["method"]),
            "blocks_sha256": _digest(json.dumps(texts[mid], sort_keys=True, ensure_ascii=False)),
            "refs": [
                {**{k: r[k] for k in _REF_KEYS},
                 "source_text_sha256": hashes[tuple(r[k] for k in _REF_KEYS)]}
                for r in card["refs"]
            ],
        })
    return modules, texts, provenance
