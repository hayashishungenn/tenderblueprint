"""S44 国家与沪苏浙标准选用模块。

对外接口保持稳定：记录构建/校验见 records，首批记录见 seed，
选用判定与三处检查见 selector。状态字典统一取 contracts 常量。
"""

from .records import (
    family_of_code,
    make_change,
    make_clause,
    make_decision,
    make_version,
    parse_date,
    validate_change,
    validate_clause,
    validate_decision,
    validate_version,
)
from .selector import (
    check,
    check_project,
    clause_status,
    impact_of_update,
    load_last_check_time,
    normalize_region,
    public_codes_for_recheck,
    render_selection_tables,
    save_last_check_time,
    select,
    select_for_segments,
)
from .seed import load_seed_records, sample_versions
from .taxonomy import (
    build_gb_coverage_report,
    classify_topics_gb,
    get_node,
    get_taxonomy_tree,
    list_nodes,
    map_legacy_unit_to_gb,
)

__all__ = [
    "build_gb_coverage_report",
    "check",
    "check_project",
    "clause_status",
    "family_of_code",
    "impact_of_update",
    "load_last_check_time",
    "load_seed_records",
    "make_change",
    "make_clause",
    "make_decision",
    "make_version",
    "normalize_region",
    "parse_date",
    "public_codes_for_recheck",
    "render_selection_tables",
    "sample_versions",
    "save_last_check_time",
    "select",
    "select_for_segments",
    "validate_change",
    "validate_clause",
    "validate_decision",
    "validate_version",
    "classify_topics_gb",
    "get_node",
    "get_taxonomy_tree",
    "list_nodes",
    "map_legacy_unit_to_gb",
]
