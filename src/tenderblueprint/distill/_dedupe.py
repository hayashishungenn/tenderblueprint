"""重复正文归属去重的公共实现（R2.2.9）。

文字型（compose）与图册型（album）共用同一归属口径：
重复正文只完整呈现一次，归属来源数最多者（同数取目录序后者）。
三方重复时中间被取代者的 suppressed 条目在循环结束后统一回填
最终归属者，避免交叉引用悬空指向已压制的块（旧实现只在取代
瞬间写入 owner，第三次取代后第一条记录仍指向已被压制的中间块）。
"""

from __future__ import annotations


def dedupe_owned_blocks(
    modules: list[dict], selected_ids: list[str], bound_all: dict
) -> tuple[set[tuple[str, str]], list[dict]]:
    """返回 (owned, suppressed_list)。

    owned 为最终归属块集合；suppressed_list 中每条含
    module_id/block_id（被压制块）与 owner_module_id/owner_block_id
    （最终归属块），并带统一 reason 文案。
    """
    by_id = {str(m.get("module_id")): m for m in modules}
    catalog_index = {str(m.get("module_id")): i for i, m in enumerate(modules)}
    owners: dict[str, tuple[str, str, int, int]] = {}
    suppressed: dict[tuple[str, str], dict] = {}
    for mid in selected_ids:
        module = by_id[mid]
        blocks = {str(b.get("id")): b for b in module.get("blocks") or []}
        for bid, text in (bound_all.get(mid) or {}).items():
            key = " ".join(str(text).split())
            if not key:
                continue
            source_count = len((blocks.get(bid) or {}).get("sources") or [])
            candidate = (source_count, catalog_index.get(mid, 0))
            existing = owners.get(key)
            if existing is None:
                owners[key] = (mid, bid, source_count, catalog_index.get(mid, 0))
            elif candidate >= (existing[2], existing[3]) and (mid, bid) != (existing[0], existing[1]):
                suppressed[(existing[0], existing[1])] = {
                    "module_id": existing[0],
                    "block_id": existing[1],
                    "owner_module_id": mid,
                    "owner_block_id": bid,
                }
                owners[key] = (mid, bid, source_count, catalog_index.get(mid, 0))
            elif (mid, bid) != (existing[0], existing[1]):
                suppressed[(mid, bid)] = {
                    "module_id": mid,
                    "block_id": bid,
                    "owner_module_id": existing[0],
                    "owner_block_id": existing[1],
                }
    owned = {(mid, bid) for mid, bid, _, _ in owners.values()}
    # R2.2.9：统一回填最终归属者（沿 owner 链追到最终 owner）。
    # key 由被压制块当前 owner 反查不直接可用，故用 owners 值集合：
    # 每个被压制条目的 owner 若本身已被压制，顺 suppressed 链追踪。
    def _final_owner(entry: dict) -> tuple[str, str]:
        seen: set[tuple[str, str]] = set()
        cur = (entry["owner_module_id"], entry["owner_block_id"])
        while cur in suppressed and cur not in seen:
            seen.add(cur)
            nxt = suppressed[cur]
            cur = (nxt["owner_module_id"], nxt["owner_block_id"])
        return cur

    deduped: list[dict] = []
    for entry in suppressed.values():
        if (entry["module_id"], entry["block_id"]) in owned:
            continue
        final_mid, final_bid = _final_owner(entry)
        deduped.append({
            **entry,
            "owner_module_id": final_mid,
            "owner_block_id": final_bid,
            "reason": "相同正文只完整呈现一次（与文字型同一去重口径），非归属块以归属页交叉引用",
        })
    return owned, deduped
