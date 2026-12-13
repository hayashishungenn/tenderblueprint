"""S52 留验与质量评测工具：冻结配置、CER/配对/单元格指标与数值核实。

边界（与任务书 S52 一致）：
- 本脚本不查询 Ollama、不调用任何模型/网络。模型摘要只从参数传入的
  摘要、``ModelInfo.summary()`` 或 s38 队列 ``meta``（只读打开 SQLite）
  冻结；测试一律使用合成值与合成队列。
- 16 页留验（``%LOCALAPPDATA%\\TenderBlueprint\\distill-six\\ocr\\held.json``，
  只读）仅供独立评测，禁止据此调参或制卡；评测时按实际状态
  （``native_ok`` / ``ocr_pending``）与类别分层报告。
- 指标与阈值：正文 CER ≤ 2%；图号图注配对正确率、表格单元格正确率
  各 ≥ 95%。每个指标都输出分子、分母、状态与未覆盖类型；分母为 0
  时状态为 ``unavailable``、速率为 ``None``、通过与否为 ``None``，
  不把 0/0 伪造为通过，并如实列入未覆盖类型。
- 缺人工对照稿时只生成标为 ``pending`` 的人工转录模板（JSON/CSV）；
  参考文本来源为模型输出/模型自评/OCR 输出时显式报错
  （``model_self_evaluation_forbidden``），禁止用模型自评替代人工对照。
- 数值、单位、适用范围、否定词逐项核实：见 ``check_numeric_fidelity``，
  输出可复跑的差异清单与待核项；不输出正文原文，只输出提及的
  数值/单位与少量上下文 cues。
- 评测结果写调用方配置的私有工作区（默认 s52 私有目录）；输出落入
  仓库目录默认拒绝（``--allow-repo-out`` 仅供合成调试显式放行）。
  仓内只放本脚本与合成测试。

指标定义：
- CER：Levenshtein 编辑距离 / 参考长度。分别报告原始 CER 与归一化
  CER；阈值作用于归一化 CER（多页聚合为总编辑距离 / 总参考长度的
  微平均，而非逐页 CER 的简单平均）。归一化步骤见
  ``NORMALIZATION_SPEC``：Unicode NFKC（全角转半角）、中文标点映射为
  等价 ASCII 标点、移除全部空白；不做大小写折叠。
- 图号图注配对：以人工标注的图/表条目为分母；同一规范化标签
  （``图 x-y`` / ``表 x-y``，全半角与空格不计）下图注文本归一化相等
  （人工未给图注文本时不计正确，只单列未核实计数，避免虚假通过）；
  缺图、缺注、图注不符分别列出，多出的识别标签单列 ``extra_labels``。
- 表格单元格：以人工标注单元格（行/列/文本）为分母，同坐标文本
  按 CER 归一化后相等计为正确；多出、缺失、不符分别列出。
  单元格坐标重复属于标注歧义，直接报错。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.distill.book_ocr import (  # noqa: E402
    PROMPT_VERSION,
    TASK_TYPES,
    RenderParams,
    build_prompt,
    write_json_atomic,
)

# ---------------------------------------------------------------------------
# 常量与错误
# ---------------------------------------------------------------------------

EVAL_VERSION = "book-quality-eval/1"
QUALITY_SCHEMA_VERSION = "book-quality/1"
HELD_PAGE_COUNT = 16
CER_THRESHOLD = 0.02
PAIRING_THRESHOLD = 0.95
CELL_THRESHOLD = 0.95

STRATUM_STATUSES: tuple[str, ...] = ("native_ok", "ocr_pending")

HELD_GUARD_NOTICE = "留验页仅供独立评测，禁止据此调参或制卡"

# CER 归一化说明（与 normalize_for_cer 实现保持一致）。
NORMALIZATION_SPEC: dict[str, Any] = {
    "raw": "原文逐字符比较，不做任何归一化（仅按 Unicode 字符计编辑距离）",
    "normalized_steps": [
        "Unicode NFKC（全角字母/数字/标点转半角）",
        "中文标点映射为等价 ASCII 标点（，。；：？！、（）【】《》“”‘’等）",
        "移除全部空白字符（含换行、制表与全角空格）",
    ],
    "case_folding": False,
    "threshold_applies_to": "cer_normalized",
    "aggregation": "多页微平均：总编辑距离 / 总参考长度",
}


class BookQualityError(RuntimeError):
    """留验评测错误，``code`` 为稳定的机读类别。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 文本归一化与编辑距离（纯函数）
# ---------------------------------------------------------------------------

_PUNCT_MAP: dict[str, str] = {
    "，": ",", "。": ".", "；": ";", "：": ":", "？": "?", "！": "!",
    "、": ",", "·": ".", "…": "...", "—": "-", "–": "-", "―": "-",
    "“": '"', "”": '"', "‘": "'", "’": "'",
    "（": "(", "）": ")", "【": "[", "】": "]",
    "《": "<", "》": ">", "〈": "<", "〉": ">",
    "「": '"', "」": '"', "『": '"', "』": '"',
    "｜": "|", "／": "/", "＼": "\\",
}
_PUNCT_TRANSLATE = str.maketrans(_PUNCT_MAP)


def _require_text(text: Any, name: str) -> str:
    if text is None:
        return ""
    if not isinstance(text, str):
        raise TypeError(f"{name} 必须是字符串")
    return text


def normalize_for_cer(text: str | None) -> str:
    """CER 归一化：NFKC + 中文标点映射 + 去除全部空白（不折叠大小写）。"""
    s = unicodedata.normalize("NFKC", _require_text(text, "text"))
    s = s.translate(_PUNCT_TRANSLATE)
    return "".join(ch for ch in s if not ch.isspace())


def levenshtein_distance(a: str, b: str) -> int:
    """字符级 Levenshtein 编辑距离（两行滚动数组实现）。"""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(
                min(
                    previous[j] + 1,  # 删除
                    current[j - 1] + 1,  # 插入
                    previous[j - 1] + (0 if ca == cb else 1),  # 替换
                )
            )
        previous = current
    return previous[-1]


def _fraction_rate(numerator: int, denominator: int) -> Fraction | None:
    if denominator == 0:
        return None
    return Fraction(numerator, denominator)


def compute_cer(reference: str | None, hypothesis: str | None) -> dict:
    """单段正文 CER（原始 + 归一化）；参考长度为 0 时 unavailable。

    分母为 0（参考为空）不论识别侧是否为空都不可定义 CER：
    状态 ``unavailable``、速率 ``None``、通过与否 ``None``。
    阈值比较用 Fraction 精确判定，恰好 2% 计为通过。
    """
    ref_raw = _require_text(reference, "reference")
    hyp_raw = _require_text(hypothesis, "hypothesis")
    ref_norm = normalize_for_cer(ref_raw)
    hyp_norm = normalize_for_cer(hyp_raw)
    dist_raw = levenshtein_distance(ref_raw, hyp_raw)
    dist_norm = levenshtein_distance(ref_norm, hyp_norm)
    len_raw = len(ref_raw)
    len_norm = len(ref_norm)
    rate_norm = _fraction_rate(dist_norm, len_norm)
    threshold = Fraction(2, 100)
    if rate_norm is None:
        status = "unavailable"
        passed: bool | None = None
        uncovered = ["cer:empty_reference"]
        numerator = 0
        denominator = 0
    else:
        passed = bool(rate_norm <= threshold)
        status = "available"
        uncovered = []
        numerator = dist_norm
        denominator = len_norm
    return {
        "status": status,
        "passed": passed,
        "threshold": CER_THRESHOLD,
        "threshold_applies_to": "cer_normalized",
        "numerator": numerator,
        "denominator": denominator,
        "rate": float(rate_norm) if rate_norm is not None else None,
        "edit_distance_raw": dist_raw,
        "reference_length_raw": len_raw,
        "cer_raw": (dist_raw / len_raw) if len_raw else None,
        "edit_distance_normalized": dist_norm,
        "reference_length_normalized": len_norm,
        "cer_normalized": float(rate_norm) if rate_norm is not None else None,
        "uncovered_types": uncovered,
    }


# ---------------------------------------------------------------------------
# 冻结评测配置
# ---------------------------------------------------------------------------


def _deep_copy_jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True))


def normalize_model_summary(raw: Any) -> dict:
    """把 ModelInfo / summary 字典 / s38 meta 归一为脱敏模型摘要。

    只保留公开安全字段；完整 digest 只保留前 16 位前缀（与
    ``ModelInfo.summary()`` 的约定一致），文本类字段不进入摘要。
    """
    if raw is not None and hasattr(raw, "summary") and callable(getattr(raw, "summary")):
        raw = raw.summary()
    if not isinstance(raw, Mapping):
        raise BookQualityError(
            "frozen_config_invalid", "缺少可用的模型摘要（需 name 与 digest 类标识）"
        )
    name = raw.get("name") or raw.get("model")
    if not isinstance(name, str) or not name.strip():
        raise BookQualityError(
            "frozen_config_invalid", "模型摘要缺少模型名称（name/model）"
        )
    out: dict[str, Any] = {"name": name.strip()}
    digest_prefix = raw.get("digest_prefix")
    digest = raw.get("digest")
    if not (isinstance(digest_prefix, str) and digest_prefix.strip()):
        if isinstance(digest, str) and digest.strip():
            digest_prefix = digest.strip()[:16]
    if isinstance(digest_prefix, str) and digest_prefix.strip():
        out["digest_prefix"] = digest_prefix.strip()
    for key in (
        "size",
        "modified_at",
        "capabilities",
        "family",
        "parameter_size",
        "template_sha256",
    ):
        if key in raw and raw[key] is not None:
            value = raw[key]
            if key == "capabilities" and isinstance(value, Sequence) and not isinstance(value, str):
                value = [str(c) for c in value]
            out[key] = _deep_copy_jsonable(value)
    return out


def _prompt_sha256(prompt_version: str, prompt_text: str | None) -> str:
    if prompt_text is not None:
        payload: dict[str, Any] = {
            "source": "explicit",
            "prompt_version": prompt_version,
            "prompt": prompt_text,
        }
    else:
        payload = {
            "source": "book_ocr_task_prompts",
            "prompt_version": prompt_version,
            "prompts": {task: build_prompt(task) for task in TASK_TYPES},
        }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _render_to_dict(render: Any) -> dict:
    if render is None:
        return RenderParams().to_dict()
    if hasattr(render, "to_dict"):
        return _deep_copy_jsonable(render.to_dict())
    if isinstance(render, Mapping):
        return _deep_copy_jsonable(dict(render))
    raise BookQualityError("frozen_config_invalid", "渲染参数必须是 RenderParams 或字典")


@dataclass(frozen=True)
class FrozenEvalConfig:
    """冻结评测配置：模型摘要、提示、渲染参数、评测版本与阈值。"""

    model_summary: Mapping[str, Any]
    prompt_version: str = PROMPT_VERSION
    prompt_text: str | None = field(default=None, repr=False)
    prompt_sha256: str = ""
    prompt_source: str = "book_ocr_task_prompts"
    render_params: Mapping[str, Any] = field(
        default_factory=lambda: RenderParams().to_dict()
    )
    queue_render: Mapping[str, Any] = field(default_factory=dict)
    generation_options: Mapping[str, Any] = field(default_factory=dict)
    eval_version: str = EVAL_VERSION
    cer_threshold: float = CER_THRESHOLD
    caption_pairing_threshold: float = PAIRING_THRESHOLD
    table_cell_threshold: float = CELL_THRESHOLD
    normalization: Mapping[str, Any] = field(
        default_factory=lambda: _deep_copy_jsonable(NORMALIZATION_SPEC)
    )

    def __post_init__(self) -> None:
        if not isinstance(self.eval_version, str) or not self.eval_version.strip():
            raise BookQualityError("frozen_config_invalid", "评测版本不能为空")
        if not isinstance(self.prompt_version, str) or not self.prompt_version.strip():
            raise BookQualityError("frozen_config_invalid", "提示版本不能为空")
        object.__setattr__(self, "model_summary", normalize_model_summary(self.model_summary))
        object.__setattr__(self, "render_params", _render_to_dict(self.render_params))
        object.__setattr__(
            self, "queue_render", _deep_copy_jsonable(dict(self.queue_render))
        )
        object.__setattr__(
            self,
            "generation_options",
            _deep_copy_jsonable(dict(self.generation_options)),
        )
        object.__setattr__(
            self, "normalization", _deep_copy_jsonable(dict(self.normalization))
        )
        for name, value in (
            ("cer_threshold", self.cer_threshold),
            ("caption_pairing_threshold", self.caption_pairing_threshold),
            ("table_cell_threshold", self.table_cell_threshold),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise BookQualityError("frozen_config_invalid", f"{name} 必须是数值阈值")
            if not (0 < float(value) <= 1):
                raise BookQualityError("frozen_config_invalid", f"{name} 必须在 (0, 1] 内")
        prompt_sha = self.prompt_sha256
        if not (isinstance(prompt_sha, str) and prompt_sha.strip()):
            prompt_sha = _prompt_sha256(self.prompt_version, self.prompt_text)
            object.__setattr__(self, "prompt_sha256", prompt_sha)

    def to_dict(self) -> dict:
        return {
            "eval_version": self.eval_version,
            "schema_version": QUALITY_SCHEMA_VERSION,
            "model_summary": _deep_copy_jsonable(dict(self.model_summary)),
            "prompt_version": self.prompt_version,
            "prompt_sha256": self.prompt_sha256,
            "prompt_source": self.prompt_source,
            "render_params": _deep_copy_jsonable(dict(self.render_params)),
            "queue_render": _deep_copy_jsonable(dict(self.queue_render)),
            "generation_options": _deep_copy_jsonable(dict(self.generation_options)),
            "thresholds": {
                "cer_max": self.cer_threshold,
                "caption_pairing_min": self.caption_pairing_threshold,
                "table_cell_min": self.table_cell_threshold,
            },
            "normalization": _deep_copy_jsonable(dict(self.normalization)),
        }

    def fingerprint(self) -> str:
        """冻结配置指纹：同一冻结输入必得同一指纹，任一维度变化即变化。"""
        blob = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()


_S38_RENDER_KEYS = ("renderer", "pillow", "scale", "longest", "region", "rotation", "stream")


def build_frozen_config(
    model_summary: Any = None,
    *,
    model_info: Any = None,
    queue_meta: Mapping[str, Any] | None = None,
    prompt_version: str = PROMPT_VERSION,
    prompt_text: str | None = None,
    render_params: Any = None,
    queue_render: Mapping[str, Any] | None = None,
    generation_options: Mapping[str, Any] | None = None,
    eval_version: str = EVAL_VERSION,
    cer_threshold: float = CER_THRESHOLD,
    caption_pairing_threshold: float = PAIRING_THRESHOLD,
    table_cell_threshold: float = CELL_THRESHOLD,
    prompt_source: str | None = None,
) -> FrozenEvalConfig:
    """组装冻结配置。来源优先级：``queue_meta`` > ``model_info`` > 参数摘要。

    模型摘要可由参数传入（测试用合成值，不查询服务），也可由 s38
    队列 ``meta`` 读取（见 ``load_s38_queue``，只读）。三者皆无 →
    显式报错，不以空摘要冒充冻结配置。
    """
    source = prompt_source
    q_render: dict[str, Any] = {}
    gen_options: dict[str, Any] = {}
    summary: Any = None
    if queue_meta is not None:
        summary = normalize_model_summary(queue_meta)
        q_render = {k: queue_meta[k] for k in _S38_RENDER_KEYS if k in queue_meta}
        if isinstance(queue_meta.get("options"), Mapping):
            gen_options = dict(queue_meta["options"])
        if prompt_text is None and isinstance(queue_meta.get("prompt"), str):
            prompt_text = queue_meta["prompt"]
        if isinstance(queue_meta.get("prompt_version"), str):
            prompt_version = queue_meta["prompt_version"]
        source = source or "s38_queue_meta"
        if render_params is None:
            declared: dict[str, Any] = {"book_ocr_defaults": RenderParams().to_dict()}
            if q_render:
                declared["s38_queue"] = q_render
            render_params = declared
    elif model_info is not None:
        summary = model_info.summary() if hasattr(model_info, "summary") else model_info
        source = source or "model_info"
    elif model_summary is not None:
        summary = model_summary
        source = source or "parameter"
    else:
        raise BookQualityError(
            "frozen_config_invalid",
            "缺少冻结模型摘要：请传入参数摘要、ModelInfo 或 s38 队列 meta（本工具不查询模型服务）",
        )
    if queue_render:
        q_render = {**q_render, **dict(queue_render)}
    if generation_options:
        gen_options = {**gen_options, **dict(generation_options)}
    return FrozenEvalConfig(
        model_summary=summary,
        prompt_version=prompt_version,
        prompt_text=prompt_text,
        prompt_source=source or ("explicit" if prompt_text is not None else "book_ocr_task_prompts"),
        render_params=_render_to_dict(render_params) if render_params is not None else RenderParams().to_dict(),
        queue_render=q_render,
        generation_options=gen_options,
        eval_version=eval_version,
        cer_threshold=cer_threshold,
        caption_pairing_threshold=caption_pairing_threshold,
        table_cell_threshold=table_cell_threshold,
    )


# ---------------------------------------------------------------------------
# 私有路径（只按环境变量拼装，不写死任何本机真实路径）
# ---------------------------------------------------------------------------


def _local_app_data() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise BookQualityError(
            "private_path_unavailable",
            "未设置 LOCALAPPDATA，无法定位私有工作区；请显式传入 held/queue/out 路径",
        )
    return Path(base)


def default_held_path() -> Path:
    return _local_app_data() / "TenderBlueprint" / "distill-six" / "ocr" / "held.json"


def default_s38_queue_path() -> Path:
    return _local_app_data() / "TenderBlueprint" / "book-workspace" / "s38" / "queue.sqlite"


def default_output_dir() -> Path:
    return _local_app_data() / "TenderBlueprint" / "book-workspace" / "s52"


# ---------------------------------------------------------------------------
# 留验记录读取（只读，脱敏：丢弃 pdf_path 等私有路径字段）
# ---------------------------------------------------------------------------


def _sanitize_held_record(record: Mapping[str, Any]) -> dict:
    out: dict[str, Any] = {}
    for key in ("page_id", "status", "category", "categories", "task_type"):
        if key in record:
            out[key] = _deep_copy_jsonable(record[key])
    return out


def load_held_records(
    path: Path | str | None = None,
    *,
    expected_count: int | None = HELD_PAGE_COUNT,
) -> list[dict]:
    """读取留验记录（只读）。默认期望恰好 16 条，可显式改期望值（测试用）。

    每条必须有唯一非空 ``page_id``；``status`` 出现时必须在
    ``native_ok`` / ``ocr_pending`` 两类内，未知状态显式报错。
    返回脱敏记录（只保留 page_id/status/category/task_type 等评测所需
    字段），不回传原件路径。
    """
    target = Path(path) if path is not None else default_held_path()
    if not target.is_file():
        raise BookQualityError(
            "held_file_missing", f"留验记录文件不存在：{target.name}", {"path_name": target.name}
        )
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BookQualityError(
            "held_file_invalid", "留验记录不可读或不是合法 JSON", {"category": "corrupt_held"}
        ) from exc
    jobs = data.get("jobs") if isinstance(data, dict) else data
    if not isinstance(jobs, list):
        raise BookQualityError("held_file_invalid", "留验记录结构异常（应为 jobs 列表）")
    if expected_count is not None and len(jobs) != expected_count:
        raise BookQualityError(
            "held_count_mismatch",
            f"留验记录数量不符：期望 {expected_count} 条，实际 {len(jobs)} 条",
            {"expected": expected_count, "actual": len(jobs)},
        )
    records: list[dict] = []
    seen: set[str] = set()
    for idx, job in enumerate(jobs):
        if not isinstance(job, dict):
            raise BookQualityError("held_file_invalid", f"留验记录第 {idx + 1} 条不是对象")
        page_id = job.get("page_id")
        if not isinstance(page_id, str) or not page_id.strip():
            raise BookQualityError("held_file_invalid", f"留验记录第 {idx + 1} 条缺少 page_id")
        if page_id in seen:
            raise BookQualityError("held_file_invalid", f"留验记录 page_id 重复：{page_id}")
        seen.add(page_id)
        status = job.get("status")
        if status is not None and status not in STRATUM_STATUSES:
            raise BookQualityError(
                "held_file_invalid",
                f"留验记录状态未知：{status!r}；允许 {list(STRATUM_STATUSES)}",
                {"page_id": page_id, "status": status},
            )
        records.append(_sanitize_held_record(job))
    return records


def held_stratum(record: Mapping[str, Any]) -> str:
    status = record.get("status")
    return str(status) if status else "unknown"


def held_category(record: Mapping[str, Any]) -> str:
    for key in ("category", "task_type"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "unknown"


def summarize_held(records: Sequence[Mapping[str, Any]]) -> dict:
    return {
        "record_count": len(records),
        "by_status": dict(Counter(held_stratum(r) for r in records)),
        "by_category": dict(Counter(held_category(r) for r in records)),
    }


# ---------------------------------------------------------------------------
# s38 队列只读读取（meta 冻结来源 + response/size/issues 预测文本）
# ---------------------------------------------------------------------------


def _queue_signature(page_id: str, status: str, raw: str) -> str:
    # 与 scripts/book_batch.py signature() / open_queue 校验同一规则。
    blob = json.dumps([page_id, status, raw], sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def load_s38_queue(path: Path | str | None = None) -> dict:
    """只读打开 s38 队列：返回 ``{meta, records}``。

    - ``meta``：队列 meta 配置原文（dict），供冻结配置读取模型摘要、
      提示与渲染/生成参数；本函数不调用模型服务。
    - ``records``：按 ``page_id`` 索引的预测记录，每条含 ``text``
      （队列 record.response 中的识别文本）、``size``、``issues``、
      ``status``、``attempts``、``elapsed``。文本只在私有进程内传递，
      不写入公开报告字段。
    记录 checksum 与 book_batch 的校验同规则；不符即报错，不静默使用。
    """
    target = Path(path) if path is not None else default_s38_queue_path()
    if not target.is_file():
        raise BookQualityError(
            "queue_file_missing", f"s38 队列文件不存在：{target.name}", {"path_name": target.name}
        )
    uri = target.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise BookQualityError("queue_unreadable", "s38 队列不可读", {"category": "queue_open"}) from exc
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "meta" not in tables or "pages" not in tables:
            raise BookQualityError("queue_unreadable", "s38 队列缺少 meta/pages 表", {"category": "queue_schema"})
        meta_rows = conn.execute("SELECT config FROM meta").fetchall()
        if len(meta_rows) != 1:
            raise BookQualityError("queue_unreadable", "s38 队列 meta 行数异常", {"category": "queue_meta"})
        try:
            meta = json.loads(meta_rows[0][0])
        except (TypeError, json.JSONDecodeError) as exc:
            raise BookQualityError("queue_unreadable", "s38 队列 meta 不是合法 JSON") from exc
        if not isinstance(meta, dict):
            raise BookQualityError("queue_unreadable", "s38 队列 meta 结构异常")
        records: dict[str, dict] = {}
        for page_id, status, raw, check in conn.execute(
            "SELECT id, status, record, checksum FROM pages"
        ):
            if _queue_signature(str(page_id), str(status), str(raw)) != check:
                raise BookQualityError(
                    "queue_unreadable",
                    "s38 队列记录校验不符，拒绝使用（不静默跳过）",
                    {"page_id": str(page_id), "category": "corrupt_record"},
                )
            try:
                record = json.loads(raw)
            except (TypeError, json.JSONDecodeError) as exc:
                raise BookQualityError(
                    "queue_unreadable", "s38 队列记录不是合法 JSON", {"page_id": str(page_id)}
                ) from exc
            if not isinstance(record, dict):
                raise BookQualityError(
                    "queue_unreadable",
                    "s38 队列记录不是 JSON 对象，拒绝使用（不静默跳过预测记录）",
                    {"page_id": str(page_id), "category": "corrupt_record"},
                )
            response = record.get("response")
            if isinstance(response, dict):
                text = str(response.get("response") or "")
            elif isinstance(response, str):
                text = response
            else:
                text = str(record.get("response_text") or record.get("text") or "")
            issues = [str(i) for i in (record.get("issues") or [])]
            if record.get("failure"):
                issues.append(f"failure:{record['failure']}")
            records[str(page_id)] = {
                "page_id": str(page_id),
                "status": str(status),
                "text": text,
                "size": record.get("size"),
                "issues": issues,
                "attempts": record.get("attempts"),
                "elapsed": record.get("elapsed"),
                "held": bool(record.get("held")),
            }
    except sqlite3.Error as exc:
        raise BookQualityError("queue_unreadable", "s38 队列读取失败", {"category": "queue_read"}) from exc
    finally:
        conn.close()
    return {"meta": meta, "records": records}


def frozen_config_from_s38_queue(
    path: Path | str | None = None, **overrides: Any
) -> FrozenEvalConfig:
    """从 s38 队列 meta（只读）冻结评测配置，不查询模型服务。"""
    loaded = load_s38_queue(path)
    return build_frozen_config(queue_meta=loaded["meta"], **overrides)


# ---------------------------------------------------------------------------
# 参考文本来源门禁：禁止用模型自评替代人工对照
# ---------------------------------------------------------------------------

FORBIDDEN_REFERENCE_SOURCES: frozenset[str] = frozenset(
    {
        "model",
        "model_output",
        "model_self_evaluation",
        "model_self_eval",
        "self_evaluation",
        "self_eval",
        "llm",
        "llm_output",
        "ocr",
        "ocr_output",
        "auto",
        "automatic",
        "machine",
        "machine_generated",
    }
)

ALLOWED_REFERENCE_SOURCES: frozenset[str] = frozenset(
    {
        "human",
        "human_transcription",
        "manual",
        "manual_transcription",
        "native_text",
        "native_pdf_text",
        "publisher_text",
    }
)


def _normalize_source_name(source: Any) -> str:
    if not isinstance(source, str):
        return ""
    return re.sub(r"[\s\-]+", "_", source.strip().lower())


def classify_reference_source(source: Any) -> str:
    """返回 ``forbidden`` / ``allowed`` / ``undeclared`` / ``unknown``。"""
    name = _normalize_source_name(source)
    if not name:
        return "undeclared"
    if name in FORBIDDEN_REFERENCE_SOURCES:
        return "forbidden"
    if name in ALLOWED_REFERENCE_SOURCES:
        return "allowed"
    return "unknown"


def require_human_reference(source: Any, *, page_id: str = "") -> str:
    """校验参考来源；模型自评显式报错，未声明/未知来源同样不放行计算。

    返回规范化后的来源名（allowed 时）。``native_text`` 等非模型
    参考与人工转录同列 allowed，但报告会按来源计数以保持透明。
    """
    kind = classify_reference_source(source)
    name = _normalize_source_name(source)
    where = f"（page_id={page_id}）" if page_id else ""
    if kind == "forbidden":
        raise BookQualityError(
            "model_self_evaluation_forbidden",
            f"禁止用模型自评替代人工对照{where}：reference_source={name!r}；"
            "请改用人工转录（human_transcription）作为参考",
            {"page_id": page_id, "reference_source": name},
        )
    if kind != "allowed":
        raise BookQualityError(
            "reference_source_undeclared",
            f"参考来源未声明或未知{where}：reference_source={name!r}；"
            "评测只接受 human/manual/native_text 等非模型参考来源",
            {"page_id": page_id, "reference_source": name},
        )
    return name


# ---------------------------------------------------------------------------
# 图号/表号图注配对（纯函数）
# ---------------------------------------------------------------------------

_CAPTION_LABEL_RE = re.compile(r"([图表])\s*(\d+)\s*[-－—–]\s*(\d+)")


def normalize_caption_label(raw: Any) -> str | None:
    """规范化图/表标签：全半角统一、去空格、数字去前导零；无法识别返回 None。"""
    if not isinstance(raw, str):
        return None
    text = unicodedata.normalize("NFKC", raw)
    match = _CAPTION_LABEL_RE.search(text)
    if not match:
        return None
    kind, chapter, number = match.group(1), int(match.group(2)), int(match.group(3))
    return f"{kind}{chapter}-{number}"


def extract_caption_labels(text: str | None) -> list[str]:
    """从文本中按出现顺序提取规范化图/表标签。"""
    s = unicodedata.normalize("NFKC", _require_text(text, "text"))
    out: list[str] = []
    for match in _CAPTION_LABEL_RE.finditer(s):
        out.append(f"{match.group(1)}{int(match.group(2))}-{int(match.group(3))}")
    return out


def _caption_from_text(text: str) -> list[dict]:
    s = unicodedata.normalize("NFKC", text)
    matches = list(_CAPTION_LABEL_RE.finditer(s))
    if not matches:
        stripped = s.strip()
        return [{"label": None, "caption": stripped}] if stripped else []
    items: list[dict] = []
    for idx, match in enumerate(matches):
        label = f"{match.group(1)}{int(match.group(2))}-{int(match.group(3))}"
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(s)
        caption = s[start:end].strip(" \t\r\n:：-—–、，,。.；;")
        items.append({"label": label, "caption": caption})
    return items


def _caption_item_from_mapping(item: Mapping[str, Any]) -> dict | None:
    kind = str(item.get("kind") or "")
    if kind in ("paragraph", "heading", "table_row", "formula", "list_item"):
        return None
    if kind in ("caption", "figure", "table_caption", "figure_caption", "image") or not kind:
        raw_label = None
        for key in ("label", "figure_label", "caption_label", "table_label", "id"):
            if isinstance(item.get(key), str) and item[key].strip():
                raw_label = item[key]
                break
        label = normalize_caption_label(raw_label) if raw_label else None
        caption = ""
        for key in ("caption", "caption_text", "title"):
            if isinstance(item.get(key), str):
                caption = item[key]
                break
        text = item.get("text")
        if label is None and isinstance(text, str):
            parsed = _caption_from_text(text)
            if parsed:
                label = parsed[0]["label"]
                if not caption:
                    caption = parsed[0]["caption"]
        elif isinstance(text, str) and not caption:
            parsed = _caption_from_text(text)
            if parsed and parsed[0]["label"] == label:
                caption = parsed[0]["caption"]
            else:
                caption = unicodedata.normalize("NFKC", text).strip()
                if label:
                    stripped = re.sub(r"^\s*[图表]\s*\d+\s*[-－—–]\s*\d+\s*", "", caption)
                    caption = stripped.strip(" \t\r\n:：-—–、，,。.；;")
        if label is None and not str(caption).strip() and not isinstance(text, str):
            return None
        caption_text = (
            str(caption)
            if isinstance(caption, str)
            else unicodedata.normalize("NFKC", str(caption or ""))
        )
        return {"label": label, "caption": caption_text}
    return None


def flatten_caption_items(value: Any) -> list[dict]:
    """把标注/识别输入归一为 ``[{label, caption}]`` 列表。

    接受：字符串（按标签切分）、字典列表（label+caption 或含标签的
    text）、块列表（kind=caption/figure 等）；kind 为正文/标题/表格行/
    公式的块跳过。未带标签的文本保留为 ``label=None`` 以便计入未覆盖。
    """
    if value is None:
        return []
    if isinstance(value, str):
        return _caption_from_text(value)
    if isinstance(value, Mapping):
        for key in ("captions", "figures", "items", "blocks"):
            if isinstance(value.get(key), list):
                return flatten_caption_items(value[key])
        single = _caption_item_from_mapping(dict(value))
        return [single] if single else []
    if isinstance(value, (list, tuple)):
        out: list[dict] = []
        for item in value:
            if isinstance(item, str):
                out.extend(_caption_from_text(item))
            elif isinstance(item, Mapping):
                parsed = _caption_item_from_mapping(item)
                if parsed is not None:
                    out.append(parsed)
            else:
                raise BookQualityError(
                    "caption_annotation_invalid", f"图注条目类型不支持：{type(item).__name__}"
                )
        return out
    raise BookQualityError(
        "caption_annotation_invalid", f"图注输入类型不支持：{type(value).__name__}"
    )


def evaluate_caption_pairing(
    reference_items: Any,
    hypothesis_items: Any,
    *,
    threshold: float = PAIRING_THRESHOLD,
) -> dict:
    """图号图注配对正确率：正确配对数 / 人工标注条目数。

    有标签的标注条目为分母；无标签标注计入分母但不可能正确。
    图注文本比较用 CER 归一化。人工未给图注文本时，该条不计正确，
    只计入 ``unverified_count`` 并列入未覆盖类型
    （``unverified_caption_text``），因此不以未核实文本虚增分子；
    若全部条目皆未核实则正确率为 0 且不通过（分母非 0 时 available
    但 passed=False）。不落全文：仅输出规范化标签与状态计数。
    分母为 0 时 unavailable。
    """
    reference = flatten_caption_items(reference_items)
    hypothesis = flatten_caption_items(hypothesis_items)
    hyp_by_label: dict[str, list[dict]] = defaultdict(list)
    for item in hypothesis:
        if item.get("label"):
            hyp_by_label[item["label"]].append(item)
    ref_labels = {i["label"] for i in reference if i.get("label")}

    correct = 0
    unverified_count = 0
    missing_figure: list[str] = []
    missing_caption: list[str] = []
    mismatched: list[dict] = []
    uncovered_items: list[dict] = []
    by_kind: dict[str, dict[str, int]] = {
        "figure": {"correct": 0, "denominator": 0},
        "table": {"correct": 0, "denominator": 0},
    }
    unverified_text = False

    for item in reference:
        label = item.get("label")
        ref_caption = str(item.get("caption") or "")
        kind_key = "table" if (label or "").startswith("表") else "figure"
        if label:
            by_kind[kind_key]["denominator"] += 1
        if not label:
            uncovered_items.append({"label": None, "reason": "unlabeled_reference"})
            continue
        candidates = hyp_by_label.get(label, [])
        if not candidates:
            missing_figure.append(label)
            continue
        ref_norm = normalize_for_cer(ref_caption)
        hyp_captions = [str(c.get("caption") or "") for c in candidates]
        if ref_norm:
            if any(normalize_for_cer(hc) == ref_norm and hc.strip() for hc in hyp_captions):
                correct += 1
                by_kind[kind_key]["correct"] += 1
            elif all(not hc.strip() for hc in hyp_captions):
                missing_caption.append(label)
            else:
                mismatched.append({"label": label, "status": "caption_text_mismatch"})
        else:
            # 人工图注为空：文本未核实，不计正确（识别侧非空也只是单列计数）。
            unverified_text = True
            unverified_count += 1
            if not any(hc.strip() for hc in hyp_captions):
                missing_caption.append(label)

    denominator = len(reference)
    extra_labels = [label for label in hyp_by_label if label not in ref_labels]
    rate = _fraction_rate(correct, denominator)
    uncovered: list[str] = []
    if denominator == 0:
        uncovered.append("figure_caption_pairing")
    if missing_figure:
        uncovered.append("missing_figure")
    if missing_caption:
        uncovered.append("missing_caption")
    if mismatched:
        uncovered.append("caption_text_mismatch")
    if unverified_text:
        uncovered.append("unverified_caption_text")
    if uncovered_items:
        uncovered.append("unlabeled_reference_caption")
    if extra_labels:
        uncovered.append("extra_hypothesis_labels")
    status = "available" if rate is not None else "unavailable"
    passed = bool(rate >= Fraction(str(threshold))) if rate is not None else None
    by_kind_out: dict[str, dict] = {}
    for kind_key, counts in by_kind.items():
        kind_rate = _fraction_rate(counts["correct"], counts["denominator"])
        by_kind_out[kind_key] = {
            "status": "available" if kind_rate is not None else "unavailable",
            "numerator": counts["correct"],
            "denominator": counts["denominator"],
            "rate": float(kind_rate) if kind_rate is not None else None,
            "passed": bool(kind_rate >= Fraction(str(threshold))) if kind_rate is not None else None,
        }
    return {
        "status": status,
        "passed": passed,
        "threshold": threshold,
        "numerator": correct,
        "denominator": denominator,
        "rate": float(rate) if rate is not None else None,
        "unverified_count": unverified_count,
        "verified_rate": float(rate) if rate is not None else None,
        "missing_figure_labels": missing_figure,
        "missing_caption_labels": missing_caption,
        "mismatched_labels": mismatched,
        "extra_labels": extra_labels,
        "uncovered_items": uncovered_items,
        "uncovered_types": uncovered,
        "by_kind": by_kind_out,
    }


# ---------------------------------------------------------------------------
# 表格单元格（人工标注 行/列/文本 对照；纯函数）
# ---------------------------------------------------------------------------


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _cell_coord(item: Mapping[str, Any], default_row: int, default_col: int) -> tuple[int, int]:
    def _fetch(*keys: str, default: int) -> int:
        for key in keys:
            if key in item:
                raw = item[key]
                if isinstance(raw, bool):
                    raise BookQualityError("cell_annotation_invalid", "单元格行/列不能是布尔值")
                try:
                    coord = int(raw)  # type: ignore[arg-type]
                except (TypeError, ValueError) as exc:
                    raise BookQualityError(
                        "cell_annotation_invalid", f"单元格行/列不是整数：{raw!r}"
                    ) from exc
                if coord < 0:
                    raise BookQualityError("cell_annotation_invalid", "单元格行/列不能为负数")
                return coord
        return default

    row = _fetch("row", "r", "row_index", default=default_row)
    col = _fetch("col", "column", "c", "col_index", default=default_col)
    return row, col


def _table_label_of(item: Mapping[str, Any], fallback: str = "") -> str:
    for key in ("table", "table_id", "table_label", "label"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            normalized = normalize_caption_label(value)
            return normalized or unicodedata.normalize("NFKC", value).strip()
    return fallback


def _flatten_cells(value: Any, table_label: str = "") -> list[dict]:
    if value is None:
        return []
    if isinstance(value, str):
        out: list[dict] = []
        row_idx = 0
        for line in value.splitlines():
            stripped = line.strip()
            if not stripped.startswith("|"):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if cells and all(re.fullmatch(r":?-{3,}:?", c or "-") for c in cells):
                continue
            for col_idx, cell in enumerate(cells):
                out.append(
                    {"table": table_label, "row": row_idx, "col": col_idx, "text": _cell_text(cell)}
                )
            row_idx += 1
        return out
    if isinstance(value, Mapping):
        mapping = dict(value)
        label = _table_label_of(mapping, table_label)
        if isinstance(mapping.get("tables"), list):
            out2: list[dict] = []
            for table in mapping["tables"]:
                out2.extend(_flatten_cells(table, label))
            return out2
        if "rows" in mapping:
            return _flatten_cells(mapping["rows"], label)
        if "cells" in mapping and "row" not in mapping and "r" not in mapping:
            cells_value = mapping["cells"]
            if isinstance(cells_value, list) and cells_value and all(
                isinstance(c, Mapping) and ("row" in c or "r" in c or "col" in c or "column" in c)
                for c in cells_value
            ):
                return [_flatten_cells(c, label)[0] for c in cells_value if _flatten_cells(c, label)]
            if isinstance(cells_value, list) and cells_value and all(
                isinstance(c, (list, tuple)) for c in cells_value
            ):
                return _flatten_cells(cells_value, label)
            # 单行 cells（标量列表）按第 0 行处理；块 dict 在列表层已先行处理。
            if isinstance(cells_value, (list, tuple)):
                return _flatten_cells([list(cells_value)], label)
            return _flatten_cells(cells_value, label)
        if any(k in mapping for k in ("text", "value", "content")):
            row, col = _cell_coord(mapping, 0, 0)
            text = next(
                (mapping[k] for k in ("text", "value", "content") if k in mapping), ""
            )
            return [{"table": label, "row": row, "col": col, "text": _cell_text(text)}]
        return []
    if isinstance(value, (list, tuple)):
        out3: list[dict] = []
        row_counter = 0
        for item in value:
            if isinstance(item, (list, tuple)):
                for col_idx, cell in enumerate(item):
                    if isinstance(cell, Mapping):
                        sub = _flatten_cells(cell, table_label)
                        has_explicit = any(
                            k in cell for k in ("row", "r", "row_index", "col", "column", "c", "col_index")
                        )
                        for entry in sub:
                            if not has_explicit:
                                entry["row"] = row_counter
                                entry["col"] = col_idx
                            if not entry.get("table"):
                                entry["table"] = table_label
                            out3.append(entry)
                    else:
                        out3.append(
                            {
                                "table": table_label,
                                "row": row_counter,
                                "col": col_idx,
                                "text": _cell_text(cell),
                            }
                        )
                row_counter += 1
            elif isinstance(item, Mapping):
                mapping2 = dict(item)
                _flags = mapping2.get("flags")
                if mapping2.get("is_footnote") or (
                    isinstance(_flags, (list, tuple)) and "footnote" in _flags
                ):
                    continue
                kind = str(mapping2.get("kind") or "")
                if kind == "table_row" or (
                    "cells" in mapping2 and "row" not in mapping2 and "text" in mapping2
                ):
                    if mapping2.get("is_footnote"):
                        continue
                    flags_value = mapping2.get("flags")
                    if isinstance(flags_value, (list, tuple)) and "footnote" in flags_value:
                        continue
                    text_value = str(mapping2.get("text") or "")
                    if text_value.startswith(("注：", "注:", "备注")):
                        continue
                    cells_value2 = mapping2.get("cells")
                    if not isinstance(cells_value2, (list, tuple)):
                        if "|" not in text_value:
                            continue
                        cells_value2 = [c.strip() for c in text_value.strip("|").split("|")]
                    scalar_cells = [_cell_text(c) for c in cells_value2]
                    if scalar_cells and all(
                        re.fullmatch(r":?-{3,}:?", c or "-") for c in scalar_cells
                    ):
                        continue
                    label2 = _table_label_of(mapping2, table_label)
                    for col_idx, cell_text in enumerate(scalar_cells):
                        out3.append(
                            {
                                "table": label2,
                                "row": row_counter,
                                "col": col_idx,
                                "text": cell_text,
                            }
                        )
                    row_counter += 1
                elif "tables" in mapping2 or "rows" in mapping2 or (
                    "cells" in mapping2 and "row" not in mapping2 and "r" not in mapping2
                ):
                    sub2 = _flatten_cells(mapping2, table_label)
                    if "cells" in mapping2 and "rows" not in mapping2 and "tables" not in mapping2:
                        # 修正单表 dict 的默认行号为当前计数（多表连续时不冲突）。
                        needs_row = not any(
                            isinstance(c, Mapping) and ("row" in c or "r" in c)
                            for c in (mapping2.get("cells") or [])
                        ) and not (
                            isinstance(mapping2.get("cells"), list)
                            and mapping2["cells"]
                            and all(isinstance(c, (list, tuple)) for c in mapping2["cells"])
                        )
                        if needs_row and row_counter:
                            for entry in sub2:
                                if entry.get("row") == 0:
                                    entry["row"] = row_counter
                    out3.extend(sub2)
                    # 网格行（list-of-list）已自带行号时同步计数器，避免后续行冲突。
                    if sub2:
                        row_counter = max(row_counter, max(e["row"] for e in sub2) + 1)
                elif any(k in mapping2 for k in ("text", "value", "content")) or any(
                    k in mapping2 for k in ("row", "col", "column")
                ):
                    out3.extend(_flatten_cells(mapping2, table_label))
                else:
                    raise BookQualityError(
                        "cell_annotation_invalid",
                        f"单元格条目无法识别：{sorted(mapping2.keys())}",
                    )
            else:
                raise BookQualityError(
                    "cell_annotation_invalid", f"单元格输入类型不支持：{type(item).__name__}"
                )
        return out3
    raise BookQualityError(
        "cell_annotation_invalid", f"单元格输入类型不支持：{type(value).__name__}"
    )


def flatten_cells(value: Any) -> list[dict]:
    """把人工标注/识别侧输入归一为 ``[{table,row,col,text}]``。

    接受：单元格字典列表（row/col/text）、行列表（list-of-list）、
    ``{cells:[...]}`` / ``{rows:[...]}`` / ``{tables:[...]}``、
    表格块列表（kind=table_row，含 cells；Markdown 分隔行与脚注行
    跳过）、Markdown 表格文本。人工标注用 (table,row,col) 三元组定位。
    """
    return _flatten_cells(value)


def evaluate_table_cells(
    reference_cells: Any,
    hypothesis_cells: Any,
    *,
    threshold: float = CELL_THRESHOLD,
) -> dict:
    """表格单元格正确率：正确单元格数 / 人工标注单元格数。

    同坐标文本按 CER 归一化（NFKC+中文标点+去空白）后相等计正确；
    缺失（少）、多出（多）、不符（错）分别列出。同坐标重复（标注
    歧义）直接报错。分母为 0 时 unavailable，不以 0/0 充当通过。
    """
    ref_list = flatten_cells(reference_cells)
    hyp_list = flatten_cells(hypothesis_cells)

    def _index(cells: list[dict], side: str) -> dict[tuple, dict]:
        index: dict[tuple, dict] = {}
        for cell in cells:
            key = (str(cell.get("table") or ""), int(cell["row"]), int(cell["col"]))
            if key in index:
                raise BookQualityError(
                    "cell_annotation_invalid",
                    f"{side}单元格坐标重复：table={key[0]!r} row={key[1]} col={key[2]}",
                    {"side": side, "table": key[0], "row": key[1], "col": key[2]},
                )
            index[key] = cell
        return index

    ref_by_key = _index(ref_list, "reference")
    hyp_by_key = _index(hyp_list, "hypothesis")
    correct = 0
    missing: list[dict] = []
    mismatched: list[dict] = []
    for key, cell in ref_by_key.items():
        hyp = hyp_by_key.get(key)
        if hyp is None:
            missing.append(
                {"table": key[0], "row": key[1], "col": key[2], "status": "missing"}
            )
        elif normalize_for_cer(cell["text"]) == normalize_for_cer(hyp["text"]):
            correct += 1
        else:
            mismatched.append(
                {"table": key[0], "row": key[1], "col": key[2], "status": "mismatched"}
            )
    extra: list[dict] = []
    for key in hyp_by_key:
        if key not in ref_by_key:
            extra.append({"table": key[0], "row": key[1], "col": key[2], "status": "extra"})
    denominator = len(ref_by_key)
    rate = _fraction_rate(correct, denominator)
    precision = _fraction_rate(correct, len(hyp_by_key))
    uncovered: list[str] = []
    if denominator == 0:
        uncovered.append("table_cells")
    if missing:
        uncovered.append("missing_cells")
    if mismatched:
        uncovered.append("mismatched_cells")
    if extra:
        uncovered.append("extra_cells")
    return {
        "status": "available" if rate is not None else "unavailable",
        "passed": bool(rate >= Fraction(str(threshold))) if rate is not None else None,
        "threshold": threshold,
        "numerator": correct,
        "denominator": denominator,
        "rate": float(rate) if rate is not None else None,
        "precision": float(precision) if precision is not None else None,
        "hypothesis_cell_count": len(hyp_by_key),
        "missing_cells": missing,
        "mismatched_cells": mismatched,
        "extra_cells": extra,
        "uncovered_types": uncovered,
    }


# ---------------------------------------------------------------------------
# 数值 / 单位 / 适用范围 / 否定词核实（纯函数，可复跑）
# ---------------------------------------------------------------------------

_UNITS: tuple[str, ...] = (
    "平方米", "平方厘米", "立方米", "立方厘米", "万元", "千瓦时", "公里",
    "千米", "厘米", "毫米", "兆帕", "千帕", "公斤", "千克", "吨",
    "米/秒", "km/h", "mm²", "mm³", "cm²", "cm³", "m²", "m³", "㎡", "㎥",
    "mm2", "mm3", "cm2", "cm3", "m2", "m3",
    "MPa", "kPa", "Pa", "kg", "mg", "kW", "MW", "kWh", "L/min", "m/min",
    "mm", "cm", "km", "mL", "℃", "°C", "%", "‰",
    "m", "g", "t", "N", "kN", "W", "L", "h", "min", "s", "d", "a",
    "元", "年", "月", "日", "天", "人", "项", "页", "台", "套", "件", "个",
    "次", "层", "户", "座", "间", "处",
)
_UNIT_NORMALIZE = {
    "㎡": "m²", "㎥": "m³", "°C": "℃",
    "m2": "m²", "mm2": "mm²", "cm2": "cm²",
    "m3": "m³", "mm3": "mm³", "cm3": "cm³",
}
_NUM_PATTERN = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_UNITS_PATTERN = "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True))
_MENTION_RE = re.compile(
    rf"(?P<r_lo>{_NUM_PATTERN})\s*(?P<r_sep>～|~|至|到)\s*(?P<r_hi>{_NUM_PATTERN})"
    rf"(?P<r_unit>\s*(?:{_UNITS_PATTERN}))?"
    rf"|(?P<h_lo>{_NUM_PATTERN})\s*-\s*(?P<h_hi>{_NUM_PATTERN})"
    rf"(?P<h_unit>\s*(?:{_UNITS_PATTERN}))"
    rf"|(?P<num>{_NUM_PATTERN})(?P<unit>\s*(?:{_UNITS_PATTERN}))?"
)
_LABEL_MASK_RE = re.compile(r"(?:图|表)\s*\d+\s*[-－—–]\s*\d+")

NEGATION_CUES: tuple[str, ...] = (
    "不得", "不应", "不能", "不可", "不允许", "禁止", "严禁", "未经",
    "无需", "不必", "不小于", "不大于", "不低于", "不高于", "不超过",
    "未", "无", "非", "不",
)
SCOPE_CUES: tuple[str, ...] = (
    "不适用于", "仅适用于", "仅限于", "适用于", "限于",
    "不包括", "包括", "不含", "除外", "以内", "以外", "范围内", "范围外",
)


def _normalize_unit(unit: str | None) -> str:
    cleaned = unicodedata.normalize("NFKC", (unit or "")).strip()
    return _UNIT_NORMALIZE.get(cleaned, cleaned)


def _decimal_value(raw: str) -> Decimal:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation as exc:  # pragma: no cover - 正则保证可解析
        raise BookQualityError("numeric_parse_invalid", f"数值无法解析：{raw!r}") from exc


def _unrecognized_unit_candidate(text: str, end: int) -> str | None:
    pos = end
    while pos < len(text) and text[pos] in " \t":
        pos += 1
    if pos >= len(text):
        return None
    tail = text[pos:pos + 4]
    # 紧跟（可隔空格/制表）字母/汉字、且非已识别单位/标点者视为未识别单位候选。
    if tail and (tail[0].isalpha() or "一" <= tail[0] <= "鿿"):
        candidate = re.match(r"[^\s。；;！？!?\n，,、：:（）()]+", tail)
        return candidate.group(0)[:4] if candidate else tail[0]
    return None


def extract_numeric_mentions(text: str | None) -> list[dict]:
    """提取数字+单位与范围表达（图/表标签先掩码，不计入数值提及）。

    每条提及含 kind（value/range）、value（或 min/max）、unit、
    raw、start/end；值无法识别单位的紧邻文字记入
    ``unrecognized_unit_candidate``，供待核清单使用。
    """
    s = unicodedata.normalize("NFKC", _require_text(text, "text"))
    masked = _LABEL_MASK_RE.sub(lambda m: " " * len(m.group(0)), s)
    mentions: list[dict] = []
    for match in _MENTION_RE.finditer(masked):
        raw = s[match.start():match.end()]
        candidate = (
            None
            if (match.group("r_unit") or match.group("h_unit") or match.group("unit"))
            else _unrecognized_unit_candidate(masked, match.end())
        )
        if match.group("r_lo") is not None or match.group("h_lo") is not None:
            lo_raw = match.group("r_lo") or match.group("h_lo")
            hi_raw = match.group("r_hi") or match.group("h_hi")
            unit_raw = match.group("r_unit") or match.group("h_unit") or ""
            lo = _decimal_value(lo_raw)
            hi = _decimal_value(hi_raw)
            mentions.append(
                {
                    "kind": "range",
                    "min": format(lo.normalize(), "f"),
                    "max": format(hi.normalize(), "f"),
                    "value": [format(lo.normalize(), "f"), format(hi.normalize(), "f")],
                    "unit": _normalize_unit(unit_raw),
                    "raw": raw,
                    "start": match.start(),
                    "end": match.end(),
                    "unrecognized_unit_candidate": candidate,
                }
            )
        else:
            value = _decimal_value(match.group("num"))
            mentions.append(
                {
                    "kind": "value",
                    "value": format(value.normalize(), "f"),
                    "unit": _normalize_unit(match.group("unit")),
                    "raw": raw,
                    "start": match.start(),
                    "end": match.end(),
                    "unrecognized_unit_candidate": candidate,
                }
            )
    return mentions


def _extract_cues(text: str, cues: Sequence[str], kind: str) -> list[dict]:
    pattern = re.compile("|".join(re.escape(c) for c in sorted(cues, key=len, reverse=True)))
    s = unicodedata.normalize("NFKC", text)
    out: list[dict] = []
    for match in pattern.finditer(s):
        start = max(
            s.rfind(sep, 0, match.start()) for sep in ("。", "；", ";", "！", "？", "!", "?", "\n")
        )
        end_candidates = [
            pos
            for sep in ("。", "；", ";", "！", "？", "!", "?", "\n")
            if (pos := s.find(sep, match.end())) != -1
        ]
        end = min(end_candidates) if end_candidates else len(s)
        out.append(
            {
                "kind": kind,
                "cue": match.group(0),
                "start": match.start(),
                "context": s[start + 1:end].strip(),
            }
        )
    return out


def extract_negation_cues(text: str | None) -> list[dict]:
    return _extract_cues(_require_text(text, "text"), NEGATION_CUES, "negation")


def extract_scope_cues(text: str | None) -> list[dict]:
    return _extract_cues(_require_text(text, "text"), SCOPE_CUES, "scope")


def check_numeric_fidelity(reference: str | None, hypothesis: str | None) -> dict:
    """逐项核实数值、单位、范围、否定词与适用范围（可复跑纯函数）。

    按出现顺序对齐数值提及并比较值/单位/范围；否定词与范围词按
    词条计数（多重集）比较。差异写入 ``differences``，无法确证的
    部分（未识别单位、无可核项、空输入）写入 ``pending_items``。
    两侧皆空时 ``status=unavailable``，不伪造通过。
    """
    ref_text = _require_text(reference, "reference")
    hyp_text = _require_text(hypothesis, "hypothesis")
    ref_mentions = extract_numeric_mentions(ref_text)
    hyp_mentions = extract_numeric_mentions(hyp_text)
    ref_neg = extract_negation_cues(ref_text)
    hyp_neg = extract_negation_cues(hyp_text)
    ref_scope = extract_scope_cues(ref_text)
    hyp_scope = extract_scope_cues(hyp_text)

    differences: list[dict] = []
    pending: list[dict] = []

    for idx, (ref_m, hyp_m) in enumerate(zip(ref_mentions, hyp_mentions)):
        if ref_m["kind"] != hyp_m["kind"]:
            differences.append(
                {
                    "type": "mention_kind_mismatch",
                    "index": idx,
                    "reference": ref_m["raw"],
                    "hypothesis": hyp_m["raw"],
                    "detail": f"提及类型不同：{ref_m['kind']} vs {hyp_m['kind']}",
                }
            )
            continue
        if ref_m["kind"] == "range":
            if ref_m["min"] != hyp_m["min"] or ref_m["max"] != hyp_m["max"]:
                differences.append(
                    {
                        "type": "range_value_mismatch",
                        "index": idx,
                        "reference": ref_m["raw"],
                        "hypothesis": hyp_m["raw"],
                        "detail": (
                            f"范围不同：{ref_m['min']}～{ref_m['max']} vs "
                            f"{hyp_m['min']}～{hyp_m['max']}"
                        ),
                    }
                )
        elif ref_m["value"] != hyp_m["value"]:
            differences.append(
                {
                    "type": "numeric_value_mismatch",
                    "index": idx,
                    "reference": ref_m["raw"],
                    "hypothesis": hyp_m["raw"],
                    "detail": f"数值不同：{ref_m['value']} vs {hyp_m['value']}",
                }
            )
        if ref_m["unit"] != hyp_m["unit"]:
            differences.append(
                {
                    "type": "unit_mismatch",
                    "index": idx,
                    "reference": ref_m["raw"],
                    "hypothesis": hyp_m["raw"],
                    "detail": f"单位不同：{ref_m['unit'] or '(无)'} vs {hyp_m['unit'] or '(无)'}",
                }
            )
    for idx in range(len(hyp_mentions), len(ref_mentions)):
        differences.append(
            {
                "type": "numeric_missing_in_hypothesis",
                "index": idx,
                "reference": ref_mentions[idx]["raw"],
                "hypothesis": None,
                "detail": "人工参考中的数值提及未在识别侧出现",
            }
        )
    for idx in range(len(ref_mentions), len(hyp_mentions)):
        differences.append(
            {
                "type": "numeric_extra_in_hypothesis",
                "index": idx,
                "reference": None,
                "hypothesis": hyp_mentions[idx]["raw"],
                "detail": "识别侧多出参考中没有的数值提及",
            }
        )

    def _compare_cues(ref_items: list[dict], hyp_items: list[dict], kind: str) -> None:
        ref_counts = Counter(i["cue"] for i in ref_items)
        hyp_counts = Counter(i["cue"] for i in hyp_items)
        for cue in sorted(set(ref_counts) | set(hyp_counts)):
            delta = ref_counts.get(cue, 0) - hyp_counts.get(cue, 0)
            if delta > 0:
                differences.append(
                    {
                        "type": f"{kind}_missing_in_hypothesis",
                        "cue": cue,
                        "count": delta,
                        "detail": f"{kind} 词 {cue!r} 在参考中出现 {ref_counts[cue]} 次，识别侧 {hyp_counts.get(cue, 0)} 次",
                    }
                )
            elif delta < 0:
                differences.append(
                    {
                        "type": f"{kind}_extra_in_hypothesis",
                        "cue": cue,
                        "count": -delta,
                        "detail": f"{kind} 词 {cue!r} 在参考中出现 {ref_counts.get(cue, 0)} 次，识别侧 {hyp_counts[cue]} 次",
                    }
                )

    _compare_cues(ref_neg, hyp_neg, "negation")
    _compare_cues(ref_scope, hyp_scope, "scope")

    for side, mentions in (("reference", ref_mentions), ("hypothesis", hyp_mentions)):
        for idx, mention in enumerate(mentions):
            candidate = mention.get("unrecognized_unit_candidate")
            if candidate:
                pending.append(
                    {
                        "type": "unrecognized_unit",
                        "side": side,
                        "index": idx,
                        "raw": mention["raw"],
                        "unit_candidate": candidate,
                        "detail": f"{side} 提及 {mention['raw']!r} 后紧跟未识别单位样文本 {candidate!r}，待人工确认单位",
                    }
                )
    if not ref_text and not hyp_text:
        pending.append({"type": "empty_input", "detail": "参考与识别文本皆空，无可核项"})
        status = "unavailable"
    elif differences:
        status = "diff_found"
    else:
        status = "pass"
        if not ref_mentions and not ref_neg and not ref_scope and not hyp_mentions and not hyp_neg and not hyp_scope:
            pending.append(
                {"type": "no_checkable_items", "detail": "文本中无数值/否定/范围词条可核，仅由 CER 覆盖"}
            )
    return {
        "status": status,
        "passed": True if status == "pass" else (False if status == "diff_found" else None),
        "differences": differences,
        "pending_items": pending,
        "checked": {
            "numeric_mentions_reference": len(ref_mentions),
            "numeric_mentions_hypothesis": len(hyp_mentions),
            "ranges_reference": sum(1 for m in ref_mentions if m["kind"] == "range"),
            "ranges_hypothesis": sum(1 for m in hyp_mentions if m["kind"] == "range"),
            "negations_reference": len(ref_neg),
            "negations_hypothesis": len(hyp_neg),
            "scope_cues_reference": len(ref_scope),
            "scope_cues_hypothesis": len(hyp_scope),
        },
        "reference_mentions": [
            {k: m[k] for k in ("kind", "value", "min", "max", "unit", "raw") if k in m}
            for m in ref_mentions
        ],
        "hypothesis_mentions": [
            {k: m[k] for k in ("kind", "value", "min", "max", "unit", "raw") if k in m}
            for m in hyp_mentions
        ],
    }


# ---------------------------------------------------------------------------
# 人工转录模板（缺对照稿时生成，标 pending）
# ---------------------------------------------------------------------------

_TEMPLATE_INSTRUCTION = (
    "人工转录模板：逐页对照原图填写正文、图注与表格；"
    "留验页仅供独立评测，禁止据此调参或制卡；填妥前状态保持 pending。"
)


def _template_page(record: Mapping[str, Any]) -> dict:
    return {
        "page_id": str(record.get("page_id") or ""),
        "status": "pending",
        "stratum": held_stratum(record),
        "category": held_category(record),
        "reference_source": "human_transcription",
        "transcriber": "",
        "reviewed_by": "",
        "body_reference_text": "",
        "caption_annotations": [],
        "table_annotations": [],
        "notes": _TEMPLATE_INSTRUCTION,
    }


def build_human_transcription_template(
    held_records: Sequence[Mapping[str, Any]],
    *,
    frozen_config: FrozenEvalConfig | None = None,
) -> dict:
    """按留验记录生成人工转录模板（JSON 结构），全部页面标 pending。"""
    pages: list[dict] = []
    for record in held_records:
        page_id = record.get("page_id")
        if not isinstance(page_id, str) or not page_id.strip():
            raise BookQualityError("held_file_invalid", "留验记录缺少 page_id，无法生成模板")
        pages.append(_template_page(record))
    return {
        "schema_version": QUALITY_SCHEMA_VERSION,
        "eval_version": EVAL_VERSION,
        "status": "pending",
        "frozen_config_fingerprint": frozen_config.fingerprint() if frozen_config else None,
        "template_kind": "human_transcription",
        "instructions": [
            _TEMPLATE_INSTRUCTION,
            "body_reference_text：正文逐字转录（看不清处标【待核】，不要猜测）。",
            "caption_annotations：每项 {label: '图 x-y', caption: '图注文本'}，图与表分别标注。",
            "table_annotations：每项 {table_label: '表 x-y', cells: [{row, col, text}]}，行列从 0 起。",
            "填妥后将对应页面 status 改为 completed 并填写 transcriber；未填页面评测记 unavailable。",
        ],
        "page_count": len(pages),
        "pages": pages,
    }


def build_human_template_csv(held_records: Sequence[Mapping[str, Any]]) -> str:
    """人工转录模板 CSV 文本（页级一行；标注以 JSON 字符串填写）。"""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "page_id", "status", "stratum", "category", "reference_source",
            "body_reference_text", "caption_annotations_json",
            "table_annotations_json", "transcriber", "reviewed_by", "notes",
        ]
    )
    for record in held_records:
        page = _template_page(record)
        writer.writerow(
            [
                page["page_id"], page["status"], page["stratum"], page["category"],
                page["reference_source"], page["body_reference_text"], "[]", "[]",
                page["transcriber"], page["reviewed_by"], page["notes"],
            ]
        )
    return buffer.getvalue()


def _ensure_output_outside_repo(path: Path, *, allow_repo_out: bool = False) -> Path:
    resolved = Path(path).resolve()
    repo = _REPO_ROOT.resolve()
    if not allow_repo_out and (resolved == repo or repo in resolved.parents):
        raise BookQualityError(
            "output_inside_repository_forbidden",
            "评测输出禁止落在仓库内（真实结果只写私有工作区）；合成测试请用仓外临时目录",
            {"category": "output_location"},
        )
    return resolved


def write_human_template(
    path: Path | str,
    held_records: Sequence[Mapping[str, Any]],
    *,
    frozen_config: FrozenEvalConfig | None = None,
    overwrite: bool = False,
    fmt: str | None = None,
    allow_repo_out: bool = False,
) -> Path:
    """写人工转录模板（.json / .csv）；已存在时默认拒绝覆盖已填模板。"""
    target = _ensure_output_outside_repo(Path(path), allow_repo_out=allow_repo_out)
    suffix = (fmt or target.suffix.lstrip(".")).lower()
    if suffix not in ("json", "csv"):
        raise BookQualityError("human_template_invalid", "人工模板只支持 .json / .csv 输出")
    if target.exists() and not overwrite:
        raise BookQualityError(
            "human_template_exists",
            "人工模板已存在，拒绝覆盖（可能已填写）；如需重生成请显式加 overwrite",
            {"path_name": target.name},
        )
    if suffix == "csv":
        content = build_human_template_csv(held_records)
    else:
        payload = build_human_transcription_template(held_records, frozen_config=frozen_config)
        content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    return target


# ---------------------------------------------------------------------------
# 评测：用例组装、聚合与分层报告
# ---------------------------------------------------------------------------

_REFERENCE_TEXT_KEYS = ("reference_text", "body_reference_text", "reference", "human_text", "body_text")
_HYPOTHESIS_TEXT_KEYS = ("hypothesis_text", "hypothesis", "ocr_text", "prediction_text", "predicted_text", "text")
_REFERENCE_CAPTION_KEYS = ("reference_captions", "reference_figures", "human_captions", "caption_annotations")
_HYPOTHESIS_CAPTION_KEYS = (
    "hypothesis_captions", "hypothesis_figures", "predicted_captions",
    "hypothesis_table_captions",
)
_HYPOTHESIS_BLOCK_KEYS = ("hypothesis_blocks", "blocks")
_REFERENCE_CELL_KEYS = ("reference_cells", "human_cells", "reference_table_cells")
_HYPOTHESIS_CELL_KEYS = ("hypothesis_cells", "predicted_cells", "hypothesis_table_cells")
_REFERENCE_TABLE_KEYS = ("reference_tables", "table_annotations", "human_tables")
_HYPOTHESIS_TABLE_KEYS = ("hypothesis_tables", "predicted_tables")


def _first_present(case: Mapping[str, Any], keys: Sequence[str]) -> tuple[bool, Any]:
    for key in keys:
        if key in case and case[key] is not None:
            return True, case[key]
    return False, None


def _case_caption_source(case: Mapping[str, Any], keys: Sequence[str]) -> tuple[bool, Any]:
    present, value = _first_present(case, keys)
    return present, value


def _case_cell_source(case: Mapping[str, Any], side: str) -> tuple[bool, Any]:
    if side == "reference":
        present, cells = _first_present(case, _REFERENCE_CELL_KEYS)
        if present:
            return True, cells
        present2, tables = _first_present(case, _REFERENCE_TABLE_KEYS)
        return present2, tables
    present, cells = _first_present(case, _HYPOTHESIS_CELL_KEYS)
    if present:
        return True, cells
    present2, tables = _first_present(case, _HYPOTHESIS_TABLE_KEYS)
    if present2:
        return True, tables
    present3, blocks = _first_present(case, _HYPOTHESIS_BLOCK_KEYS)
    if present3 and isinstance(blocks, (list, tuple)):
        table_blocks = [
            b for b in blocks
            if isinstance(b, Mapping) and str(b.get("kind") or "") == "table_row"
        ]
        if table_blocks:
            return True, table_blocks
    return False, None


def _aggregate_metrics(case_results: Sequence[dict], config: FrozenEvalConfig) -> dict:
    cer_cases = [
        c for c in case_results
        if c.get("_cer") and c["_cer"].get("status") == "available"
    ]
    dist_raw = sum(c["_cer"]["edit_distance_raw"] for c in cer_cases)
    len_raw = sum(c["_cer"]["reference_length_raw"] for c in cer_cases)
    dist_norm = sum(c["_cer"]["edit_distance_normalized"] for c in cer_cases)
    len_norm = sum(c["_cer"]["reference_length_normalized"] for c in cer_cases)
    rate_norm = _fraction_rate(dist_norm, len_norm)
    cer_passed = bool(rate_norm <= Fraction(str(config.cer_threshold))) if rate_norm is not None else None
    cer_uncovered = sorted({u for c in case_results for u in (c.get("_cer") or {}).get("uncovered_types", [])})
    if len_norm == 0:
        cer_uncovered = sorted(set(cer_uncovered) | {"cer"})
    cer_metric = {
        "status": "available" if rate_norm is not None else "unavailable",
        "passed": cer_passed,
        "threshold": config.cer_threshold,
        "threshold_applies_to": "cer_normalized",
        "numerator": dist_norm,
        "denominator": len_norm,
        "rate": float(rate_norm) if rate_norm is not None else None,
        "edit_distance_raw": dist_raw,
        "reference_length_raw": len_raw,
        "cer_raw": (dist_raw / len_raw) if len_raw else None,
        "edit_distance_normalized": dist_norm,
        "reference_length_normalized": len_norm,
        "cer_normalized": float(rate_norm) if rate_norm is not None else None,
        "case_count": len(cer_cases),
        "uncovered_types": cer_uncovered,
    }

    def _aggregate_simple(key: str, threshold: float, denom_zero_label: str) -> dict:
        cases = [c for c in case_results if c.get(key)]
        numerator = sum(c[key]["numerator"] for c in cases if c[key]["status"] == "available")
        denominator = sum(c[key]["denominator"] for c in cases)
        rate = _fraction_rate(numerator, denominator)
        uncovered = sorted({u for c in cases for u in c[key].get("uncovered_types", [])})
        if denominator == 0:
            uncovered = sorted(set(uncovered) | {denom_zero_label})
        out = {
            "status": "available" if rate is not None else "unavailable",
            "passed": bool(rate >= Fraction(str(threshold))) if rate is not None else None,
            "threshold": threshold,
            "numerator": numerator,
            "denominator": denominator,
            "rate": float(rate) if rate is not None else None,
            "case_count": sum(1 for c in cases if c[key]["status"] == "available"),
            "uncovered_types": uncovered,
        }
        return out

    pairing = _aggregate_simple("_pairing", config.caption_pairing_threshold, "figure_caption_pairing")
    # 配对缺图/缺注等明细从逐页结果汇总（不重复堆原文）。
    pairing["missing_figure_labels"] = sorted(
        {label for c in case_results if c.get("_pairing") for label in c["_pairing"].get("missing_figure_labels", [])}
    )
    pairing["missing_caption_labels"] = sorted(
        {label for c in case_results if c.get("_pairing") for label in c["_pairing"].get("missing_caption_labels", [])}
    )
    pairing["extra_labels"] = sorted(
        {label for c in case_results if c.get("_pairing") for label in c["_pairing"].get("extra_labels", [])}
    )
    pairing["unverified_count"] = sum(
        int(c["_pairing"].get("unverified_count", 0) or 0)
        for c in case_results if c.get("_pairing")
    )
    pairing["mismatched_count"] = sum(
        len(c["_pairing"].get("mismatched_labels", []))
        for c in case_results if c.get("_pairing")
    )
    by_kind_pairing: dict[str, dict] = {}
    for kind_key in ("figure", "table"):
        num = sum(
            (c["_pairing"].get("by_kind") or {}).get(kind_key, {}).get("numerator", 0)
            for c in case_results if c.get("_pairing")
        )
        den = sum(
            (c["_pairing"].get("by_kind") or {}).get(kind_key, {}).get("denominator", 0)
            for c in case_results if c.get("_pairing")
        )
        kind_rate = _fraction_rate(num, den)
        by_kind_pairing[kind_key] = {
            "status": "available" if kind_rate is not None else "unavailable",
            "numerator": num,
            "denominator": den,
            "rate": float(kind_rate) if kind_rate is not None else None,
            "passed": bool(kind_rate >= Fraction(str(config.caption_pairing_threshold))) if kind_rate is not None else None,
            "uncovered_types": [] if den else [kind_key],
        }
    pairing["by_kind"] = by_kind_pairing

    cells = _aggregate_simple("_cells", config.table_cell_threshold, "table_cells")
    cells["missing_cell_count"] = sum(
        len(c["_cells"].get("missing_cells", [])) for c in case_results if c.get("_cells")
    )
    cells["mismatched_cell_count"] = sum(
        len(c["_cells"].get("mismatched_cells", [])) for c in case_results if c.get("_cells")
    )
    cells["extra_cell_count"] = sum(
        len(c["_cells"].get("extra_cells", [])) for c in case_results if c.get("_cells")
    )
    return {"cer": cer_metric, "caption_pairing": pairing, "table_cells": cells}


def _empty_pairing_by_kind() -> dict:
    return {
        "figure": {
            "status": "unavailable",
            "numerator": 0,
            "denominator": 0,
            "rate": None,
            "passed": None,
            "uncovered_types": ["figure"],
        },
        "table": {
            "status": "unavailable",
            "numerator": 0,
            "denominator": 0,
            "rate": None,
            "passed": None,
            "uncovered_types": ["table"],
        },
    }


def _unavailable_metric(kind_label: str, reason: str, threshold: float) -> dict:
    out: dict[str, Any] = {
        "status": "unavailable",
        "passed": None,
        "threshold": threshold,
        "numerator": 0,
        "denominator": 0,
        "rate": None,
        "uncovered_types": [kind_label],
        "reason": reason,
    }
    if kind_label == "caption_pairing":
        out["by_kind"] = _empty_pairing_by_kind()
        out["missing_figure_labels"] = []
        out["missing_caption_labels"] = []
        out["extra_labels"] = []
        out["mismatched_labels"] = []
        out["uncovered_items"] = []
    return out


def evaluate_cases(
    cases: Sequence[Mapping[str, Any]],
    config: FrozenEvalConfig,
    *,
    held_records: Sequence[Mapping[str, Any]] | None = None,
) -> dict:
    """对评测用例计算指标并分层聚合（纯函数，不写盘、不含正文原文）。

    用例字段（参考侧须显式声明非模型来源，见模块 docstring）：
    ``page_id``（必填）、``status``/``stratum``、``category``、
    ``reference_source``、``reference_text``、``hypothesis_text``、
    ``reference_captions``、``hypothesis_captions``、
    ``reference_cells``/``reference_tables``、
    ``hypothesis_cells``/``hypothesis_tables``/``hypothesis_blocks``。
    缺参考（或来源未声明）→ 该页指标 unavailable 并记 pending，
    不计算、不充当通过；来源为模型自评类 → 显式报错中止。
    """
    if not isinstance(config, FrozenEvalConfig):
        raise BookQualityError("frozen_config_invalid", "evaluate_cases 需要 FrozenEvalConfig")
    held_by_page: dict[str, Mapping[str, Any]] = {}
    if held_records is not None:
        for record in held_records:
            pid = record.get("page_id")
            if isinstance(pid, str):
                held_by_page[pid] = record

    case_results: list[dict] = []
    pending_items: list[dict] = []
    source_counts: Counter = Counter()
    seen_page_ids: set[str] = set()

    for case in cases:
        if not isinstance(case, Mapping):
            raise BookQualityError("case_invalid", "评测用例必须是对象")
        page_id = case.get("page_id")
        if not isinstance(page_id, str) or not page_id.strip():
            raise BookQualityError("case_invalid", "评测用例缺少 page_id")
        if page_id in seen_page_ids:
            raise BookQualityError(
                "case_invalid",
                f"评测用例 page_id 重复：{page_id}（拒绝重复计数）",
                {"page_id": page_id, "category": "duplicate_page_id"},
            )
        seen_page_ids.add(page_id)
        held = held_by_page.get(page_id, {})
        stratum = (
            case.get("status")
            or case.get("stratum")
            or held.get("status")
            or "unknown"
        )
        category = case.get("category") or held_category(held) if held else case.get("category") or "unknown"
        if not isinstance(category, str) or not category.strip():
            category = "unknown"
        source_raw = case.get("reference_source")
        source_kind = classify_reference_source(source_raw)
        source_name = _normalize_source_name(source_raw) or None
        if source_kind == "forbidden":
            # 显式错误：禁止用模型自评替代人工对照（整批中止，不静默跳过该页）。
            require_human_reference(source_raw, page_id=page_id)
        if source_name:
            source_counts[source_name] += 1

        ref_text_present, ref_text_value = _first_present(case, _REFERENCE_TEXT_KEYS)
        hyp_text_present, hyp_text_value = _first_present(case, _HYPOTHESIS_TEXT_KEYS)
        ref_cap_present, ref_cap_value = _case_caption_source(case, _REFERENCE_CAPTION_KEYS)
        hyp_cap_present, hyp_cap_value = _case_caption_source(case, _HYPOTHESIS_CAPTION_KEYS)
        if not hyp_cap_present:
            blocks_present, blocks_value = _first_present(case, _HYPOTHESIS_BLOCK_KEYS)
            if blocks_present and isinstance(blocks_value, (list, tuple)):
                block_caps = [
                    b for b in blocks_value
                    if isinstance(b, Mapping)
                    and str(b.get("kind") or "") in ("caption", "figure", "table_caption", "figure_caption")
                ]
                if block_caps:
                    hyp_cap_present, hyp_cap_value = True, block_caps
        ref_cell_present, ref_cell_value = _case_cell_source(case, "reference")
        hyp_cell_present, hyp_cell_value = _case_cell_source(case, "hypothesis")

        has_reference = ref_text_present or ref_cap_present or ref_cell_present
        allowed = source_kind == "allowed"
        numeric_check: dict | None = None
        cer_metric: dict
        pairing_metric: dict
        cells_metric: dict
        if not has_reference:
            reason = "missing_human_reference"
            cer_metric = _unavailable_metric("cer", reason, config.cer_threshold)
            pairing_metric = _unavailable_metric("caption_pairing", reason, config.caption_pairing_threshold)
            cells_metric = _unavailable_metric("table_cells", reason, config.table_cell_threshold)
            pending_items.append(
                {"type": "human_reference_pending", "page_id": page_id, "detail": "缺人工对照稿，指标 unavailable"}
            )
            case_status = "pending_human_reference"
        elif not allowed:
            reason = "reference_source_undeclared"
            cer_metric = _unavailable_metric("cer", reason, config.cer_threshold)
            pairing_metric = _unavailable_metric("caption_pairing", reason, config.caption_pairing_threshold)
            cells_metric = _unavailable_metric("table_cells", reason, config.table_cell_threshold)
            pending_items.append(
                {
                    "type": "human_reference_pending",
                    "page_id": page_id,
                    "detail": "参考来源未声明或未知，未予计算，待确认人工来源后复跑",
                }
            )
            case_status = "pending_human_reference"
        else:
            case_status = "evaluated"
            if ref_text_present:
                hyp_text = hyp_text_value if hyp_text_present else ""
                cer_metric = compute_cer(ref_text_value, hyp_text)
                numeric_check = check_numeric_fidelity(ref_text_value, hyp_text or "")
                for pend in numeric_check.get("pending_items", []):
                    pending_items.append({"page_id": page_id, **pend})
            else:
                cer_metric = _unavailable_metric("cer", "no_reference_text", config.cer_threshold)
            if ref_cap_present:
                pairing_metric = evaluate_caption_pairing(
                    ref_cap_value, hyp_cap_value if hyp_cap_present else [],
                    threshold=config.caption_pairing_threshold,
                )
            else:
                pairing_metric = _unavailable_metric(
                    "caption_pairing", "no_reference_captions", config.caption_pairing_threshold
                )
                pairing_metric["by_kind"] = {
                    "figure": {"status": "unavailable", "numerator": 0, "denominator": 0, "rate": None, "passed": None, "uncovered_types": ["figure"]},
                    "table": {"status": "unavailable", "numerator": 0, "denominator": 0, "rate": None, "passed": None, "uncovered_types": ["table"]},
                }
            if ref_cell_present:
                cells_metric = evaluate_table_cells(
                    ref_cell_value, hyp_cell_value if hyp_cell_present else [],
                    threshold=config.table_cell_threshold,
                )
            else:
                cells_metric = _unavailable_metric(
                    "table_cells", "no_reference_cells", config.table_cell_threshold
                )

        case_results.append(
            {
                "page_id": page_id,
                "stratum": str(stratum),
                "category": str(category),
                "reference_source": source_name,
                "status": case_status,
                "numeric_check": numeric_check,
                "_cer": cer_metric if cer_metric.get("status") == "available" else _unavailable_cer_for_agg(cer_metric),
                "_pairing": pairing_metric if "numerator" in pairing_metric else pairing_metric,
                "_cells": cells_metric,
                "_cer_public": cer_metric,
            }
        )

    metrics = _aggregate_metrics(case_results, config)
    available = [m for m in metrics.values() if m["status"] == "available"]
    has_pending = any(c["status"] == "pending_human_reference" for c in case_results)
    if any(m["passed"] is False for m in available):
        overall_status = "failed"
    elif available and (has_pending or any(m["status"] != "available" for m in metrics.values())):
        overall_status = "passed_with_uncovered"
    elif available:
        overall_status = "passed"
    else:
        overall_status = "unavailable"

    def _strata(key_name: str) -> dict:
        groups: dict[str, list[dict]] = defaultdict(list)
        for result in case_results:
            groups[str(result.get(key_name) or "unknown")].append(result)
        return {
            name: {
                "case_count": len(members),
                "pending_human_reference_count": sum(
                    1 for m in members if m["status"] == "pending_human_reference"
                ),
                "metrics": _aggregate_metrics(members, config),
            }
            for name, members in sorted(groups.items())
        }

    public_cases: list[dict] = []
    for result in case_results:
        public_cases.append(
            {
                "page_id": result["page_id"],
                "stratum": result["stratum"],
                "category": result["category"],
                "reference_source": result["reference_source"],
                "status": result["status"],
                "metrics": {
                    "cer": result["_cer_public"],
                    "caption_pairing": result["_pairing"],
                    "table_cells": result["_cells"],
                },
                "numeric_check": result["numeric_check"],
            }
        )

    held_summary: dict[str, Any] = {"guard": HELD_GUARD_NOTICE, "used_for_tuning": False, "used_for_card_creation": False}
    if held_records is not None:
        held_summary.update(summarize_held(list(held_records)))
    uncovered_union = sorted(
        {u for metric in metrics.values() for u in metric.get("uncovered_types", [])}
    )
    return {
        "schema_version": QUALITY_SCHEMA_VERSION,
        "eval_version": config.eval_version,
        "frozen_config": config.to_dict(),
        "frozen_config_fingerprint": config.fingerprint(),
        "status": overall_status,
        "metrics": metrics,
        "strata": {
            "by_status": _strata("stratum"),
            "by_category": _strata("category"),
        },
        "held": held_summary,
        "reference_sources": dict(source_counts),
        "pending_items": pending_items,
        "uncovered_types": uncovered_union,
        "case_count": len(case_results),
        "cases": public_cases,
    }


def _unavailable_cer_for_agg(metric: dict) -> dict:
    """CER unavailable 时的聚合占位（距离/长度皆 0，不进入可用分母）。"""
    return {
        "status": "unavailable",
        "passed": None,
        "edit_distance_raw": 0,
        "reference_length_raw": 0,
        "edit_distance_normalized": 0,
        "reference_length_normalized": 0,
        "uncovered_types": list(metric.get("uncovered_types", [])),
    }


# ---------------------------------------------------------------------------
# 用例组装：留验 + s38 队列预测 + 人工对照稿合并
# ---------------------------------------------------------------------------


def build_cases_from_held_and_queue(
    held_records: Sequence[Mapping[str, Any]],
    queue_records: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict]:
    """以留验记录为骨架、s38 队列 response 为识别文本组装待评测用例。

    参考侧一律留空（``reference_source=None``），须由人工对照稿合并
    （``merge_human_references``）后才可计算指标；``native_ok`` 页
    通常不在 OCR 队列中，识别文本记 None。
    """
    records = queue_records or {}
    cases: list[dict] = []
    for record in held_records:
        page_id = str(record.get("page_id") or "")
        queued = records.get(page_id) or {}
        text = queued.get("text")
        cases.append(
            {
                "page_id": page_id,
                "status": held_stratum(record),
                "category": held_category(record),
                "reference_source": None,
                "reference_text": None,
                "hypothesis_text": text if isinstance(text, str) and text else None,
                "hypothesis_issues": list(queued.get("issues") or []),
                "queue_status": queued.get("status"),
            }
        )
    return cases


def _human_payload_to_map(human: Any) -> dict[str, dict]:
    """把人工对照稿（模板 JSON 或用例列表）归一为 page_id → 参考字段。"""
    entries: list[Any] | None = None
    if isinstance(human, Mapping) and isinstance(human.get("pages"), list):
        entries = human["pages"]
        out: dict[str, dict] = {}
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            page_id = entry.get("page_id")
            if not isinstance(page_id, str) or not page_id.strip():
                continue
            body = entry.get("body_reference_text") or entry.get("reference_text") or entry.get("body_text")
            captions = entry.get("caption_annotations") or entry.get("reference_captions")
            tables = entry.get("table_annotations") or entry.get("reference_tables")
            cells = entry.get("reference_cells") or entry.get("human_cells")
            ref: dict[str, Any] = {
                "reference_source": entry.get("reference_source") or "human_transcription",
            }
            has_content = False
            if isinstance(body, str) and body:
                ref["reference_text"] = body
                has_content = True
            if isinstance(captions, list) and captions:
                ref["reference_captions"] = captions
                has_content = True
            if tables:
                ref["reference_tables"] = tables
                has_content = True
            if cells:
                ref["reference_cells"] = cells
                has_content = True
            if has_content:
                out[page_id] = ref
        return out
    if isinstance(human, Mapping) and isinstance(human.get("cases"), list):
        entries = human["cases"]
    elif isinstance(human, list):
        entries = human
    if entries is not None:
        out2: dict[str, dict] = {}
        for entry in entries:
            if isinstance(entry, Mapping) and isinstance(entry.get("page_id"), str):
                out2[entry["page_id"]] = dict(entry)
        return out2
    raise BookQualityError(
        "human_reference_invalid", "人工对照稿结构异常（应为模板 pages 或 cases 列表）"
    )


def merge_human_references(
    cases: Sequence[Mapping[str, Any]], human: Any
) -> list[dict]:
    """把人工对照稿按 page_id 合并进用例（不修改入参用例）。

    模板来源默认 ``human_transcription``；条目中的来源若为模型自评
    类，合并后由 ``evaluate_cases`` 显式报错，不在此处静默改写。
    无内容的模板页不写入参考，保持 pending。
    """
    ref_map = _human_payload_to_map(human)
    merged: list[dict] = []
    for case in cases:
        new_case = dict(case)
        page_id = str(case.get("page_id") or "")
        ref = ref_map.get(page_id)
        if ref:
            for key in (
                "reference_text", "reference_captions", "reference_cells",
                "reference_tables", "reference_source",
            ):
                if key in ref and ref[key] is not None:
                    new_case[key] = ref[key]
            if "reference_source" not in ref and ref.get("reference_source"):
                new_case["reference_source"] = ref["reference_source"]
        merged.append(new_case)
    return merged


# ---------------------------------------------------------------------------
# CLI（template / evaluate / check-text；不查询任何模型服务）
# ---------------------------------------------------------------------------


def _load_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BookQualityError("input_file_invalid", f"输入 JSON 不可读：{path.name}") from exc


def _cmd_template(args: argparse.Namespace) -> int:
    held = load_held_records(args.held, expected_count=args.expected_count)
    out = Path(args.out) if args.out else default_output_dir() / "human-transcription-template.json"
    fmt = args.format or out.suffix.lstrip(".") or "json"
    config: FrozenEvalConfig | None = None
    if args.queue is not None:
        config = frozen_config_from_s38_queue(args.queue)
    written = write_human_template(
        out, held, frozen_config=config, overwrite=args.overwrite, fmt=fmt,
        allow_repo_out=args.allow_repo_out,
    )
    summary = summarize_held(held)
    print(
        json.dumps(
            {
                "command": "template",
                "status": "pending",
                "page_count": summary["record_count"],
                "by_status": summary["by_status"],
                "by_category": summary["by_category"],
                "output_file": written.name,
            },
            ensure_ascii=False,
        )
    )
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    held = load_held_records(args.held, expected_count=args.expected_count)
    queue_records: dict[str, dict] = {}
    config: FrozenEvalConfig
    if args.model_summary_file is not None:
        raw_summary = _load_json_file(Path(args.model_summary_file))
        config = build_frozen_config(
            raw_summary,
            prompt_version=args.prompt_version,
            prompt_text=args.prompt_text,
            eval_version=args.eval_version,
        )
        if args.queue is not None and Path(args.queue).is_file():
            queue_records = load_s38_queue(args.queue)["records"]
    elif args.queue is not None:
        loaded = load_s38_queue(args.queue)
        queue_records = loaded["records"]
        config = build_frozen_config(
            queue_meta=loaded["meta"],
            prompt_version=args.prompt_version if args.prompt_version != PROMPT_VERSION else PROMPT_VERSION,
            prompt_text=args.prompt_text,
            eval_version=args.eval_version,
        )
        # queue prompt_version 优先于默认值已在 build_frozen_config 内处理；
        # 若 CLI 显式改了版本则覆盖（重建时以显式值为准）。
        if args.prompt_version != PROMPT_VERSION:
            config = build_frozen_config(
                queue_meta=loaded["meta"],
                prompt_version=args.prompt_version,
                prompt_text=args.prompt_text,
                eval_version=args.eval_version,
            )
    else:
        # 默认私有 s38 队列（只读）；缺文件时显式报错，不查询模型服务。
        loaded = load_s38_queue(None)
        queue_records = loaded["records"]
        config = build_frozen_config(queue_meta=loaded["meta"], eval_version=args.eval_version)

    cases = build_cases_from_held_and_queue(held, queue_records)
    if args.human_reference is not None:
        cases = merge_human_references(cases, _load_json_file(Path(args.human_reference)))
    report = evaluate_cases(cases, config, held_records=held)

    out_dir = _ensure_output_outside_repo(
        Path(args.out_dir) if args.out_dir else default_output_dir(),
        allow_repo_out=args.allow_repo_out,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = write_json_atomic(out_dir / "book-quality-report.json", report)

    template_written: bool | None = None
    template_path = out_dir / "human-transcription-template.json"
    has_pending = any(
        item.get("type") == "human_reference_pending" for item in report.get("pending_items", [])
    )
    if has_pending:
        try:
            write_human_template(
                template_path, held, frozen_config=config,
                overwrite=args.overwrite, allow_repo_out=True,
            )
            template_written = True
        except BookQualityError as exc:
            if exc.code != "human_template_exists":
                raise
            template_written = False
    print(
        json.dumps(
            {
                "command": "evaluate",
                "status": report["status"],
                "metrics": {
                    name: {
                        "status": metric["status"],
                        "numerator": metric["numerator"],
                        "denominator": metric["denominator"],
                        "rate": metric["rate"],
                        "passed": metric["passed"],
                    }
                    for name, metric in report["metrics"].items()
                },
                "pending_count": len(report.get("pending_items", [])),
                "report_file": report_path.name,
                "template_file": template_path.name if has_pending else None,
                "template_written": template_written,
            },
            ensure_ascii=False,
        )
    )
    return {"passed": 0, "passed_with_uncovered": 0, "failed": 1, "unavailable": 2}[report["status"]]


def _cmd_check_text(args: argparse.Namespace) -> int:
    def _read(path: str) -> str:
        try:
            return Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise BookQualityError("input_file_invalid", f"文本文件不可读：{Path(path).name}") from exc

    result = check_numeric_fidelity(_read(args.reference_file), _read(args.hypothesis_file))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"pass": 0, "diff_found": 1, "unavailable": 2}[result["status"]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="S52 留验与质量评测（不查询模型服务；留验仅供独立评测）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_template = sub.add_parser("template", help="生成 pending 人工转录模板（JSON/CSV）")
    p_template.add_argument("--held", default=None, help="留验记录路径（默认私有 held.json）")
    p_template.add_argument("--out", default=None, help="模板输出文件（默认私有 s52 目录）")
    p_template.add_argument("--queue", default=None, help="可选 s38 队列（只读，用于冻结配置指纹）")
    p_template.add_argument("--format", choices=("json", "csv"), default=None)
    p_template.add_argument("--expected-count", type=int, default=HELD_PAGE_COUNT)
    p_template.add_argument("--overwrite", action="store_true")
    p_template.add_argument("--allow-repo-out", action="store_true", help="仅合成调试：允许输出进仓库")
    p_template.set_defaults(func=_cmd_template)

    p_eval = sub.add_parser("evaluate", help="独立评测留验页（缺人工对照则 unavailable 并生成模板）")
    p_eval.add_argument("--held", default=None)
    p_eval.add_argument("--queue", default=None, help="s38 队列路径（默认私有 s38/queue.sqlite，只读）")
    p_eval.add_argument("--human-reference", default=None, help="人工对照稿 JSON（模板填妥版或用例列表）")
    p_eval.add_argument("--model-summary-file", default=None, help="参数传入的模型摘要 JSON（不查询服务）")
    p_eval.add_argument("--out-dir", default=None, help="私有输出目录（默认 s52 私有目录）")
    p_eval.add_argument("--prompt-version", default=PROMPT_VERSION)
    p_eval.add_argument("--prompt-text", default=None)
    p_eval.add_argument("--eval-version", default=EVAL_VERSION)
    p_eval.add_argument("--expected-count", type=int, default=HELD_PAGE_COUNT)
    p_eval.add_argument("--overwrite", action="store_true", help="允许覆盖既有人工模板")
    p_eval.add_argument("--allow-repo-out", action="store_true", help="仅合成调试：允许输出进仓库")
    p_eval.set_defaults(func=_cmd_evaluate)

    p_check = sub.add_parser("check-text", help="数值/单位/否定/范围逐项核实（两份 UTF-8 文本）")
    p_check.add_argument("--reference-file", required=True)
    p_check.add_argument("--hypothesis-file", required=True)
    p_check.set_defaults(func=_cmd_check_text)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except BookQualityError as exc:
        print(json.dumps({"error_code": exc.code, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ALLOWED_REFERENCE_SOURCES",
    "CER_THRESHOLD",
    "CELL_THRESHOLD",
    "EVAL_VERSION",
    "FORBIDDEN_REFERENCE_SOURCES",
    "HELD_GUARD_NOTICE",
    "HELD_PAGE_COUNT",
    "NORMALIZATION_SPEC",
    "PAIRING_THRESHOLD",
    "QUALITY_SCHEMA_VERSION",
    "BookQualityError",
    "FrozenEvalConfig",
    "build_cases_from_held_and_queue",
    "build_frozen_config",
    "build_human_template_csv",
    "build_human_transcription_template",
    "check_numeric_fidelity",
    "classify_reference_source",
    "compute_cer",
    "default_held_path",
    "default_output_dir",
    "default_s38_queue_path",
    "evaluate_caption_pairing",
    "evaluate_cases",
    "evaluate_table_cells",
    "extract_caption_labels",
    "extract_negation_cues",
    "extract_numeric_mentions",
    "extract_scope_cues",
    "flatten_caption_items",
    "flatten_cells",
    "frozen_config_from_s38_queue",
    "held_category",
    "held_stratum",
    "levenshtein_distance",
    "load_held_records",
    "load_s38_queue",
    "main",
    "merge_human_references",
    "normalize_caption_label",
    "normalize_for_cer",
    "normalize_model_summary",
    "require_human_reference",
    "summarize_held",
    "write_human_template",
]
