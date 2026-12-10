"""单日历工作日映射（Phase 3）。

输入为 CPM 的整数工作日索引，输出项目日历中的实际日期。支持：
- 自定义每周工作日（周一=1 … 周日=7）
- 法定节假日（不工作）
- 调休补班日（即使落在周末也工作，优先级高于节假日）

限制：仅支持项目级单日历；多日历、小时级班次、时区换算未实现。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

MAX_SEARCH_DAYS = 3660


class CalendarError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def parse_iso_date(value: str, field: str = "date") -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise CalendarError(
            "invalid_date", f"{field} 不是有效日期（YYYY-MM-DD）: {value!r}"
        ) from exc


@dataclass(frozen=True)
class WorkCalendar:
    calendar_id: str
    workweek: frozenset[int]
    holidays: frozenset[date] = frozenset()
    extra_workdays: frozenset[date] = frozenset()
    name: str = ""

    def __post_init__(self) -> None:
        if not self.calendar_id or not self.calendar_id.strip():
            raise CalendarError("invalid_calendar_id", "日历 ID 不能为空")
        if not self.workweek:
            raise CalendarError("invalid_workweek", f"日历 {self.calendar_id} 没有工作日")
        if any(day < 1 or day > 7 for day in self.workweek):
            raise CalendarError(
                "invalid_workweek", f"日历 {self.calendar_id} 工作日必须在 1–7"
            )

    @classmethod
    def default(cls, calendar_id: str = "default") -> "WorkCalendar":
        return cls(calendar_id=calendar_id, workweek=frozenset({1, 2, 3, 4, 5}))

    @classmethod
    def from_dict(cls, item: dict) -> "WorkCalendar":
        calendar_id = str(item.get("calendar_id") or "").strip()
        raw_workweek = item.get("workweek")
        if not isinstance(raw_workweek, list) or not raw_workweek:
            raise CalendarError(
                "invalid_workweek", f"日历 {calendar_id or '(空)'} 缺少 workweek"
            )
        if any(
            isinstance(day, bool) or not isinstance(day, int) for day in raw_workweek
        ):
            raise CalendarError("invalid_workweek", "workweek 必须为整数数组")
        holidays: set[date] = set()
        for entry in item.get("holidays") or []:
            if not isinstance(entry, dict) or not entry.get("date"):
                raise CalendarError("invalid_holiday", "holidays 条目缺少 date")
            holidays.add(parse_iso_date(str(entry["date"]), "holidays.date"))
        extra: set[date] = set()
        for value in item.get("extra_workdays") or []:
            extra.add(parse_iso_date(str(value), "extra_workdays"))
        return cls(
            calendar_id=calendar_id,
            workweek=frozenset(raw_workweek),
            holidays=frozenset(holidays),
            extra_workdays=frozenset(extra),
            name=str(item.get("name") or ""),
        )

    def is_workday(self, day: date) -> bool:
        if day in self.extra_workdays:
            return True
        if day in self.holidays:
            return False
        return day.isoweekday() in self.workweek

    def start_on_or_after(self, day: date) -> date:
        current = day
        for _ in range(MAX_SEARCH_DAYS):
            if self.is_workday(current):
                return current
            current += timedelta(days=1)
        raise CalendarError(
            "calendar_no_workday",
            f"日历 {self.calendar_id} 在 {day.isoformat()} 后 {MAX_SEARCH_DAYS} 天内没有工作日",
        )

    def date_at(self, start: date, index: int) -> date:
        """将 CPM 工作日索引映射为日期；索引 0 为项目首个工作日。"""
        current = self.start_on_or_after(start)
        if index == 0:
            return current
        if index > 0:
            remaining = index
            for _ in range(MAX_SEARCH_DAYS * 200):
                current += timedelta(days=1)
                if self.is_workday(current):
                    remaining -= 1
                    if remaining == 0:
                        return current
            raise CalendarError(
                "calendar_range_exceeded",
                f"工作日索引 {index} 超出日历 {self.calendar_id} 可映射范围",
            )
        remaining = -index
        for _ in range(MAX_SEARCH_DAYS * 200):
            current -= timedelta(days=1)
            if self.is_workday(current):
                remaining -= 1
                if remaining == 0:
                    return current
        raise CalendarError(
            "calendar_range_exceeded",
            f"工作日索引 {index} 超出日历 {self.calendar_id} 可映射范围",
        )
