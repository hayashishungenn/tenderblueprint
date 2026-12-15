"""本地历史参考库（S02）：私有配置、只读增量索引、脱敏检索。

调用约定见 ``skills/tenderblueprint/references/authoring/reference-library.md``。
本包不写主 CLI；薄脚本入口为 ``skills/tenderblueprint/scripts/reflib.py``。
"""

from .config import (
    DEFAULT_ALLOWED_FORMATS,
    LibraryConfig,
    ReferenceRoot,
    ReflibError,
    default_config_path,
    default_index_dir,
    example_config,
    load_config,
    resolve_index_dir,
    save_config,
    validate_config,
)
from .indexer import (
    get_sample,
    index_path_for,
    is_placeholder_name,
    list_samples,
    load_index,
    public_list_item,
    public_summary,
    sample_id_for,
    scan_library,
    select_samples,
)

__all__ = [
    "DEFAULT_ALLOWED_FORMATS",
    "LibraryConfig",
    "ReferenceRoot",
    "ReflibError",
    "default_config_path",
    "default_index_dir",
    "example_config",
    "get_sample",
    "index_path_for",
    "is_placeholder_name",
    "list_samples",
    "load_config",
    "load_index",
    "public_list_item",
    "public_summary",
    "resolve_index_dir",
    "sample_id_for",
    "save_config",
    "scan_library",
    "select_samples",
    "validate_config",
]
