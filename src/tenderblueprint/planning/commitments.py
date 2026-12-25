from datetime import date
from json import dumps

from .work_calendar import WorkCalendar
from ..requirements.resume import _certificate_display


def schedule_section(data, anonymous):
    calendar = WorkCalendar.from_dict(data["calendar"])
    start = calendar.start_on_or_after(date.fromisoformat(data["start"]))
    crew = data["daily_workers"]
    if not crew or any(type(n) is not int or n < 0 for n in crew):
        raise ValueError("逐日劳动力应为非负整数人数")
    dates = [calendar.date_at(start, i).isoformat() for i in range(len(crew))]
    check = date.fromisoformat(data["check_date"])
    manager = data["manager"]
    cert = manager["certificate"]
    status, expiry, label = _certificate_display(cert, check)
    name = "项目经理" if anonymous else manager["name"]
    facts = dict(start=dates[0], finish=dates[-1], peak=max(crew),
                 duration=len(crew), manager=name, expiry=expiry)
    summary = (f"计划开工 {dates[0]}，计划完工 {dates[-1]}，共 {len(crew)} 个工作日，"
               f"劳动力峰值 {max(crew)} 人。")
    def literal(text):
        return "text(" + dumps(str(text), ensure_ascii=False) + ")"
    lines = ['#metadata((block_id: "schedule"))', '#'+literal(summary),
             "", "== 进度与资源计划", "",
             '#table(columns: (auto, auto, 1fr), table.header([日期], [人数], [投入比例]),']
    for day, n in zip(dates, crew):
        lines.append(f'[{day}], [{n}], rect(width: {100*n/max(1,max(crew)):.3f}%, height: 6pt, fill: black),')
    lines += [")", "", "== 项目经理简历", "",
              '#metadata((block_id: "manager"))',
              '#table(columns: (auto, 1fr), [岗位], [项目经理], [人员], '+literal(name)+
              ', [履历], '+literal("按暗标要求隐去" if anonymous else manager["experience"])+
              ', [证书有效期], '+literal(expiry)+', [核对结论], '+literal(label)+')']
    return facts, "\n".join(lines), {"status": status, "check_date": str(check),
                                    "basis": cert.get("validity_basis") or expiry, "dates": dates}
