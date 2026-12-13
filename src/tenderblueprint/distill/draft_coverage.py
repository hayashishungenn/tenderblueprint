"""S40 编制卡主题覆盖。仅统计候选，来源及正文由 S34 另行核验。"""

from __future__ import annotations

from .catalog_coverage import CATEGORY_ORDER, UNIT_DEFS

# 标题只取主主题，避免小标题或相邻工序给另一专业误记覆盖。
# 多组条件的单元只接受全名，例如屋面或防水单独出现时均不记屋面防水。
_TOPICS = {name: name for _, name, _ in UNIT_DEFS}
for _, name, groups in UNIT_DEFS:
    if len(groups) == 1:
        _TOPICS.update(dict.fromkeys(groups[0], name))
_TOPICS.update({
    "冬季施工": "冬期施工",
    "雨期施工": "雨季施工",
    "安全文明施工": "安全文明",
    "给水排水": "给排水",
    "暖通空调": "暖通",
    "建筑电气": "电气",
    "土方工程": "土方",
    "砌筑工程": "砌体",
    "装饰改造": "装修改造",
    "应急预案": "应急组织",
    "防尘降尘": "扬尘治理",
})


def draft_coverage(cards: list[dict]) -> dict:
    """按目录顺序列出命中数和缺项，不输出私有标题、原文、定位或路径。

    非空 topic 优先于标题。未登记主题只返回从 1 开始的卡序号。
    counts 记录输入卡数，covered 按单元去重。审核和正式调用始终不计。
    """
    counts = {name: 0 for _, name, _ in UNIT_DEFS}
    unmatched = []
    for index, card in enumerate(cards, 1):
        topic = card.get("topic")
        if topic is None or (isinstance(topic, str) and not topic.strip()):
            title = card.get("title")
            topic = title.partition("·")[0] if isinstance(title, str) else None
        unit = _TOPICS.get(topic.strip()) if isinstance(topic, str) else None
        if unit is None:
            unmatched.append(index)
        else:
            counts[unit] += 1

    categories = {}
    for category in CATEGORY_ORDER:
        names = [name for group, name, _ in UNIT_DEFS if group == category]
        categories[category] = {
            "total": len(names),
            "covered": sum(counts[name] > 0 for name in names),
        }
    gaps = [name for name, n in counts.items() if not n]
    return {
        "total": len(counts),
        "covered": len(counts) - len(gaps),
        "gaps": gaps,
        "counts": counts,
        "card_count": len(cards),
        "unmatched": unmatched,
        "categories": categories,
        "draft_only": True,
        "approved": 0,
        "callable": 0,
        "release_ready": False,
        "formal_manifest": False,
    }
