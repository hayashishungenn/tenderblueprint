"""R49：先核对来源的工作日长度，再导入工期及依赖时距。"""

import pytest

from tenderblueprint.interchange.mspdi import MspdiError, mspdi_to_internal
from tenderblueprint.interchange.xer import XERError, xer_to_internal


def _project(settings: str) -> str:
    return (
        '<Project xmlns="http://schemas.microsoft.com/project">'
        f"{settings}<Tasks><Task><UID>1</UID><Name>A</Name>"
        "<Duration>PT40H0M0S</Duration></Task></Tasks></Project>"
    )


def _xer(*daily_hours: str) -> str:
    calendar = ""
    if daily_hours:
        calendar = "%T\tCALENDAR\n%F\tclndr_id\tclndr_name\tday_hr_cnt\tweek_hr_cnt\n"
        calendar += "".join(
            f"%R\t{i}\tCalendar\t{hours}\t{50 if hours == '10' else 40}\n"
            for i, hours in enumerate(daily_hours, start=1)
        )
    return (
        calendar
        + "%T\tTASK\n%F\ttask_id\ttask_code\ttask_name\ttarget_drtn_hr_cnt\n"
        "%R\t1\tA\tWork\t40\n"
        "%T\tTASKPRED\n%F\ttask_id\tpred_task_id\tpred_type\tlag_hr_cnt\n%E\n"
    )


@pytest.mark.parametrize("minutes", ["600", "450", "0", "", "bad", "4_80"])
def test_mspdi_rejects_unknown_or_unsupported_day(minutes: str) -> None:
    with pytest.raises(MspdiError, match="MinutesPerDay"):
        mspdi_to_internal(_project(f"<MinutesPerDay>{minutes}</MinutesPerDay>"))


def test_mspdi_rejects_conflicting_day_lengths() -> None:
    with pytest.raises(MspdiError, match="MinutesPerDay"):
        mspdi_to_internal(_project("<MinutesPerDay>480</MinutesPerDay><MinutesPerDay>600</MinutesPerDay>"))


@pytest.mark.parametrize("settings", ["", "<MinutesPerDay>480</MinutesPerDay>"])
def test_mspdi_default_or_eight_hour_day(settings: str) -> None:
    assert mspdi_to_internal(_project(settings))["activities"][0]["duration_days"] == 5


@pytest.mark.parametrize("hours", ["10", "7.5", "0", "", "NaN", "8.0000000000000001"])
def test_xer_rejects_unknown_or_unsupported_day(hours: str) -> None:
    with pytest.raises(XERError, match="day_hr_cnt"):
        xer_to_internal(_xer(hours))


def test_xer_checks_every_calendar() -> None:
    with pytest.raises(XERError, match="day_hr_cnt"):
        xer_to_internal(_xer("8", "10"))


@pytest.mark.parametrize("hours", [(), ("8",), ("8.00",)])
def test_xer_default_or_eight_hour_day(hours: tuple[str, ...]) -> None:
    assert xer_to_internal(_xer(*hours))["activities"][0]["duration_days"] == 5
