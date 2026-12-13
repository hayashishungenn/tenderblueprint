"""S48 Skill 核心：位于可安装包内，Skill 脚本仅转发参数。

- intent： 一句话调用解析与入口路由（纯函数）
- state： 分步状态、断点比较、局部失效、三方冲突、状态消息
- capability： 包内资源定位、私有库只读探测、演示/真实入口守卫
- region： 地域切换差异与受影响页计算（合成档案）
- drills： 六类交接演练核心实现
"""
from __future__ import annotations

from .capability import (
    SkillEntryError,
    assert_module_usable,
    find_private_leaks,
    guard_entry,
    locate_resources,
    mark_demo_entry,
    probe_capabilities,
    probe_private_library,
)
from .intent import ROUTES, diff_against_hard_constraints, parse_intent, route_intent
from .region import compare_region_profiles, region_switch_invalidation
from .state import (
    DIGEST_CATEGORIES,
    STEPS,
    SkillStateError,
    build_status_message,
    digest_of,
    first_incomplete_step,
    invalidate_affected,
    load_last_good,
    load_state,
    mark_completed,
    new_state,
    record_failure,
    record_manual_edit,
    register_evidence,
    register_signoff,
    resolve_three_way,
    resume_compare,
    save_state,
    set_page_index,
    three_way_diff,
)

__all__ = [
    "ROUTES", "STEPS", "DIGEST_CATEGORIES",
    "SkillEntryError", "SkillStateError",
    "parse_intent", "route_intent", "diff_against_hard_constraints",
    "locate_resources", "probe_capabilities", "probe_private_library",
    "assert_module_usable", "guard_entry", "mark_demo_entry", "find_private_leaks",
    "new_state", "mark_completed", "record_failure", "register_evidence",
    "register_signoff", "set_page_index", "record_manual_edit",
    "invalidate_affected", "resume_compare", "first_incomplete_step",
    "three_way_diff", "resolve_three_way", "build_status_message",
    "save_state", "load_state", "load_last_good", "digest_of",
    "compare_region_profiles", "region_switch_invalidation",
]
