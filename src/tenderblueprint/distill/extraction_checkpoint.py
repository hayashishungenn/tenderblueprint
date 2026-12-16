"""抽取检查点（S106）：离线、绑定内容/范围/版本，续跑不重做、不错续。

检查点文件为单个 JSON（原子写：临时文件替换），标准库实现，不联网、
不启动常驻服务、不依赖云端解析/向量库/队列。检查点头部绑定：

- ``input_digest``：输入内容的规范摘要（调用方以 ``digest_input`` 生成，
  或直接传入预先算好的摘要）；内容变化则拒绝续跑。
- ``scope``：本次抽取范围标识（如来源集/标段/章节范围）；范围变化
  拒绝续跑，避免用旧范围的进度冒充新范围。
- ``extractor_version``：抽取器实现版本；版本变化拒绝续跑，须新建
  检查点重新抽取（不静默沿用旧结果）。

逐项记录按 ``item_id`` 绑定 ``item_digest``（单件内容摘要）：同 id
内容变更后拒绝标 done；重复 mark_done、已 done 项重新入队未显式
reset 时重复执行，检查点在 ``pending`` 中排除已完成项，调用方据此
不重复处理。加载时头部三要素任一不一致显式报错（``checkpoint_mismatch``），
不静默错续；文件损坏显式报错（``checkpoint_invalid``），不把损坏
检查点当空进度从头重做而不留痕。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


class ExtractionCheckpointError(RuntimeError):
    """抽取检查点错误，``code`` 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


CHECKPOINT_FORMAT = "tenderblueprint-extraction-checkpoint"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canon(value) -> str:
    """规范 JSON 摘要：排序键、紧凑分隔，保证跨进程可复现。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def digest_input(content) -> str:
    """输入内容摘要。content 为 str/bytes/dict/list/标量，规范后 sha256。"""
    if isinstance(content, bytes):
        return hashlib.sha256(content).hexdigest()
    if isinstance(content, str):
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    return hashlib.sha256(_canon(content).encode("utf-8")).hexdigest()


def digest_item(content) -> str:
    """单件内容摘要（与 digest_input 同口径，便于调用方统一生成）。"""
    return digest_input(content)


class ExtractionCheckpoint:
    """绑定输入内容、范围、版本的逐项抽取检查点。

    典型流程：``cp = ExtractionCheckpoint.load_or_create(path, ...)`` →
    ``for item in cp.pending(items)`` 抽取 → ``cp.mark_done(id, ...)`` →
    进程中断后同参数加载，``pending`` 只剩未完成项，不重复已完成项。
    """

    def __init__(self, path: Path | str, *, input_digest: str, scope: str,
                 extractor_version: str, data: dict | None = None):
        if not str(input_digest or "").strip():
            raise ExtractionCheckpointError(
                "checkpoint_binding_missing", "缺少 input_digest 绑定")
        if not str(scope or "").strip():
            raise ExtractionCheckpointError(
                "checkpoint_binding_missing", "缺少 scope 绑定")
        if not str(extractor_version or "").strip():
            raise ExtractionCheckpointError(
                "checkpoint_binding_missing", "缺少 extractor_version 绑定")
        self.path = Path(path).expanduser()
        self.input_digest = str(input_digest)
        self.scope = str(scope)
        self.extractor_version = str(extractor_version)
        self._data: dict = data if data is not None else self._empty()

    def _empty(self) -> dict:
        return {
            "format": CHECKPOINT_FORMAT,
            "input_digest": self.input_digest,
            "scope": self.scope,
            "extractor_version": self.extractor_version,
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "done": {},
        }

    def _check_binding(self, stored: dict) -> None:
        mismatches = {}
        expected = {
            "input_digest": self.input_digest,
            "scope": self.scope,
            "extractor_version": self.extractor_version,
        }
        for key, want in expected.items():
            got = stored.get(key)
            if got != want:
                mismatches[key] = {"expected": want, "found": got}
        if mismatches:
            raise ExtractionCheckpointError(
                "checkpoint_mismatch",
                "检查点绑定不一致，拒绝错续（须新建检查点）: "
                + ", ".join(sorted(mismatches)),
                {"mismatches": mismatches})

    @classmethod
    def load(cls, path: Path | str, *, input_digest: str, scope: str,
             extractor_version: str) -> "ExtractionCheckpoint":
        """加载已有检查点并校验绑定；文件不存在或不可读显式报错。"""
        p = Path(path).expanduser()
        if not p.is_file():
            raise ExtractionCheckpointError(
                "checkpoint_missing", f"检查点不存在: {p}")
        try:
            stored = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ExtractionCheckpointError(
                "checkpoint_invalid", f"检查点不可读: {exc}") from exc
        if not isinstance(stored, dict) or stored.get("format") != CHECKPOINT_FORMAT:
            raise ExtractionCheckpointError(
                "checkpoint_invalid", "检查点格式不符")
        if not isinstance(stored.get("done"), dict):
            raise ExtractionCheckpointError(
                "checkpoint_invalid", "检查点 done 必须是对象")
        cp = cls(p, input_digest=input_digest, scope=scope,
                 extractor_version=extractor_version, data=stored)
        cp._check_binding(stored)
        return cp

    @classmethod
    def load_or_create(cls, path: Path | str, *, input_digest: str, scope: str,
                       extractor_version: str) -> "ExtractionCheckpoint":
        """文件存在时按 load 校验后返回；不存在时新建空检查点（不落盘，
        首次 mark_done/save 才写入）。文件损坏仍显式报错，不静默重建。"""
        p = Path(path).expanduser()
        if p.is_file():
            return cls.load(p, input_digest=input_digest, scope=scope,
                            extractor_version=extractor_version)
        return cls(p, input_digest=input_digest, scope=scope,
                   extractor_version=extractor_version)

    def done_ids(self) -> set[str]:
        return set(self._data.get("done") or {})

    def is_done(self, item_id: str) -> bool:
        return str(item_id) in self.done_ids()

    def pending(self, items: list[dict]) -> list[dict]:
        """返回尚未完成的条目（深拷贝，不回写调用方）。

        条目须含 ``item_id``；已 done 条目若内容摘要与检查点记录不一致，
        显式报错（``checkpoint_item_changed``），不静默重做或跳过。
        """
        import copy
        out: list[dict] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ExtractionCheckpointError(
                    "checkpoint_item_invalid", f"条目必须是对象: {item!r}")
            item_id = str(item.get("item_id") or "").strip()
            if not item_id:
                raise ExtractionCheckpointError(
                    "checkpoint_item_missing",
                    f"条目缺少 item_id（下标 {index}）")
            record = (self._data.get("done") or {}).get(item_id)
            if record is None:
                out.append(copy.deepcopy(item))
                continue
            digest = item.get("item_digest")
            if digest is None:
                digest = digest_item(item.get("content", item))
            if str(digest) != str(record.get("item_digest") or ""):
                raise ExtractionCheckpointError(
                    "checkpoint_item_changed",
                    f"条目 {item_id} 内容摘要与检查点记录不一致，拒绝续跑",
                    {"item_id": item_id,
                     "expected": record.get("item_digest"),
                     "found": str(digest)})
        return out

    def mark_done(self, item_id: str, *, item_digest: str, result_digest: str = "") -> dict:
        """标记单件完成并原子落盘。重复标记同一 item_id 显式报错。

        ``item_digest`` 为该件输入内容摘要（调用方以 digest_item 生成）；
        同 id 摘要不同视为内容变更，报错不覆盖旧记录。
        """
        item_id = str(item_id or "").strip()
        if not item_id:
            raise ExtractionCheckpointError(
                "checkpoint_item_missing", "mark_done 缺少 item_id")
        if not str(item_digest or "").strip():
            raise ExtractionCheckpointError(
                "checkpoint_item_digest_missing",
                f"条目 {item_id} 缺少 item_digest")
        done = self._data.setdefault("done", {})
        existing = done.get(item_id)
        if existing is not None:
            if str(existing.get("item_digest") or "") == str(item_digest):
                raise ExtractionCheckpointError(
                    "checkpoint_duplicate",
                    f"条目 {item_id} 已标记完成，重复执行被拒绝",
                    {"item_id": item_id})
            raise ExtractionCheckpointError(
                "checkpoint_item_changed",
                f"条目 {item_id} 内容摘要已变更，拒绝覆盖旧检查点记录",
                {"item_id": item_id,
                 "expected": existing.get("item_digest"),
                 "found": str(item_digest)})
        record = {
            "item_id": item_id,
            "item_digest": str(item_digest),
            "result_digest": str(result_digest or ""),
            "done_at": _utc_now(),
        }
        done[item_id] = record
        self.save()
        return dict(record)

    def save(self) -> Path:
        """原子写出检查点：同目录临时文件后替换，不留半成品。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data["input_digest"] = self.input_digest
        self._data["scope"] = self.scope
        self._data["extractor_version"] = self.extractor_version
        self._data["updated_at"] = _utc_now()
        tmp = self.path.parent / f".{self.path.name}.{uuid.uuid4().hex[:12]}.tmp"
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8", newline="\n")
        tmp.replace(self.path)
        return self.path

    def summary(self) -> dict:
        done = self._data.get("done") or {}
        return {
            "format": CHECKPOINT_FORMAT,
            "input_digest": self.input_digest,
            "scope": self.scope,
            "extractor_version": self.extractor_version,
            "done_count": len(done),
            "done_ids": sorted(done),
            "updated_at": self._data.get("updated_at", ""),
        }


__all__ = [
    "CHECKPOINT_FORMAT",
    "ExtractionCheckpoint",
    "ExtractionCheckpointError",
    "digest_input",
    "digest_item",
]
