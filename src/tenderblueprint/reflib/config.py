"""本地参考库私有配置。

配置只存在于本机私有目录（默认见 ``default_config_path``），不进公开仓库。
真实绝对路径、索引位置、文件名单只写该私有文件与私有索引，不写死 D 盘。
macOS/Linux 用同一配置结构，根路径由用户按本机映射填写。
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_ENV = "TENDERBLUEPRINT_REFLIB_CONFIG"
INDEX_ENV = "TENDERBLUEPRINT_REFLIB_INDEX_DIR"

DEFAULT_ALLOWED_FORMATS = (
    "pdf", "docx", "pptx", "xlsx", "dxf",
    "png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp", "gif",
    "txt", "md", "markdown", "csv", "zip",
)

SENSITIVITY_LEVELS = ("private", "internal", "public")

_ROOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_ALLOWED_ROOT_KEYS = {
    "id", "path", "label", "purpose", "allowed_formats", "enabled", "sensitivity",
}
_ALLOWED_TOP_KEYS = {"version", "index_dir", "roots"}


class ReflibError(RuntimeError):
    """参考库错误，``code`` 为稳定机器码（如 reference_root_unavailable）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass
class ReferenceRoot:
    id: str
    path: str
    label: str = ""
    purpose: str = "historical-bid-reference"
    allowed_formats: tuple[str, ...] = DEFAULT_ALLOWED_FORMATS
    enabled: bool = True
    sensitivity: str = "private"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["allowed_formats"] = list(self.allowed_formats)
        return data


@dataclass
class LibraryConfig:
    roots: list[ReferenceRoot] = field(default_factory=list)
    index_dir: str | None = None
    version: int = 1

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "index_dir": self.index_dir,
            "roots": [r.to_dict() for r in self.roots],
        }

    def enabled_roots(self) -> list[ReferenceRoot]:
        return [r for r in self.roots if r.enabled]


def default_config_path() -> Path:
    """返回本机私有配置默认路径（不创建）。"""
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    system = os.name
    if system == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "TenderBlueprint" / "reference-library.json"
    # 非 Windows：优先 XDG，其次 ~/.config；macOS 同样适用（用户可用环境变量覆盖）
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "TenderBlueprint" / "reference-library.json"


def default_index_dir(config_path: Path | None = None) -> Path:
    """默认索引目录：配置文件同级 ``index/``，与配置同属私有目录。"""
    override = os.environ.get(INDEX_ENV)
    if override:
        return Path(override).expanduser().resolve()
    cfg = config_path or default_config_path()
    return cfg.resolve().parent / "index"


def resolve_index_dir(cfg: LibraryConfig, config_path: Path | None = None) -> Path:
    if INDEX_ENV_is_set():
        return Path(os.environ[INDEX_ENV]).expanduser().resolve()
    if cfg.index_dir:
        p = Path(cfg.index_dir).expanduser()
        if not p.is_absolute():
            anchor = (config_path or default_config_path()).resolve().parent
            p = anchor / p
        return p.resolve()
    return default_index_dir(config_path)


def INDEX_ENV_is_set() -> bool:
    return bool(os.environ.get(INDEX_ENV))


def _norm_format(value: object) -> str:
    if not isinstance(value, str):
        raise ReflibError("config_invalid", f"allowed_formats 必须是字符串列表，收到: {value!r}")
    fmt = value.strip().lower().lstrip(".")
    if not fmt or "/" in fmt or "\\" in fmt:
        raise ReflibError("config_invalid", f"allowed_formats 含非法格式: {value!r}")
    return fmt


def validate_config(data: object) -> LibraryConfig:
    if not isinstance(data, dict):
        raise ReflibError("config_invalid", "参考库配置顶层必须是 JSON 对象")
    unknown = set(data) - _ALLOWED_TOP_KEYS
    if unknown:
        raise ReflibError(
            "config_invalid",
            f"参考库配置含未知顶层字段: {sorted(unknown)}；允许字段: {sorted(_ALLOWED_TOP_KEYS)}",
        )
    version = data.get("version", 1)
    if version != 1:
        raise ReflibError("config_invalid", f"不支持的参考库配置版本: {version!r}")
    index_dir = data.get("index_dir")
    if index_dir is not None and not isinstance(index_dir, str):
        raise ReflibError("config_invalid", "index_dir 必须是字符串或 null")
    roots_raw = data.get("roots")
    if not isinstance(roots_raw, list) or not roots_raw:
        raise ReflibError("config_invalid", "配置 roots 必须是非空列表")
    roots: list[ReferenceRoot] = []
    seen: set[str] = set()
    for i, raw in enumerate(roots_raw):
        if not isinstance(raw, dict):
            raise ReflibError("config_invalid", f"roots[{i}] 必须是对象")
        unknown_root = set(raw) - _ALLOWED_ROOT_KEYS
        if unknown_root:
            raise ReflibError(
                "config_invalid",
                f"roots[{i}] 含未知字段: {sorted(unknown_root)}；允许字段: {sorted(_ALLOWED_ROOT_KEYS)}",
            )
        rid = raw.get("id")
        if not isinstance(rid, str) or not _ROOT_ID_RE.match(rid):
            raise ReflibError(
                "config_invalid",
                f"roots[{i}].id 必须是小写字母/数字开头、仅含字母数字下划线连字符的标识，收到: {rid!r}",
            )
        if rid in seen:
            raise ReflibError("config_invalid", f"roots 含重复 id: {rid}")
        seen.add(rid)
        path = raw.get("path")
        if not isinstance(path, str) or not path.strip():
            raise ReflibError("config_invalid", f"roots[{i}].path 必须是非空字符串")
        sensitivity = raw.get("sensitivity", "private")
        if sensitivity not in SENSITIVITY_LEVELS:
            raise ReflibError(
                "config_invalid",
                f"roots[{i}].sensitivity 必须是 {list(SENSITIVITY_LEVELS)} 之一，收到: {sensitivity!r}",
            )
        fmts_raw = raw.get("allowed_formats", list(DEFAULT_ALLOWED_FORMATS))
        if not isinstance(fmts_raw, list) or not fmts_raw:
            raise ReflibError("config_invalid", f"roots[{i}].allowed_formats 必须是非空列表")
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ReflibError("config_invalid", f"roots[{i}].enabled 必须是布尔值")
        roots.append(
            ReferenceRoot(
                id=rid,
                path=path.strip(),
                label=str(raw.get("label", "")),
                purpose=str(raw.get("purpose", "historical-bid-reference")),
                allowed_formats=tuple(dict.fromkeys(_norm_format(f) for f in fmts_raw)),
                enabled=enabled,
                sensitivity=sensitivity,
            )
        )
    return LibraryConfig(roots=roots, index_dir=index_dir, version=1)


import json  # noqa: E402  (保持 validate/load 同处)


def load_config(path: Path | str | None = None) -> tuple[LibraryConfig, Path]:
    """读取私有配置，返回 (配置, 实际配置文件路径)。

    配置文件不存在时抛 ``config_missing``（不当作空库），提示先 init-config。
    """
    cfg_path = Path(path).expanduser() if path else default_config_path()
    if not cfg_path.is_file():
        raise ReflibError(
            "config_missing",
            f"参考库配置文件不存在: {cfg_path}；请先运行 reflib init-config 生成模板并填写本机参考根",
        )
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ReflibError("config_invalid", f"参考库配置不是合法 JSON: {exc}") from exc
    except OSError as exc:
        raise ReflibError("config_unreadable", f"参考库配置不可读: {exc}") from exc
    return validate_config(data), cfg_path.resolve()


def save_config(cfg: LibraryConfig, path: Path | str) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = validate_config(cfg.to_dict())
    text = json.dumps(data.to_dict(), ensure_ascii=False, indent=2) + "\n"
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(target)
    return target.resolve()


def example_config() -> LibraryConfig:
    """无真实路径的示例配置模板：占位路径须由用户按本机实际目录替换。"""
    return LibraryConfig(
        roots=[
            ReferenceRoot(
                id="example-history",
                path="<your-reference-root-1>",
                label="本机历史参考根示例（替换为实际授权目录）",
                purpose="historical-bid-reference",
            )
        ],
        index_dir=None,
    )
