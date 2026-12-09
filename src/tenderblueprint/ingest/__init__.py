"""输入资料索引与文本层提取。"""

from .indexer import (
    IngestError,
    detect_type,
    index_inputs,
    sha256_file,
    source_id_for,
)

__all__ = [
    "IngestError",
    "detect_type",
    "index_inputs",
    "sha256_file",
    "source_id_for",
]
