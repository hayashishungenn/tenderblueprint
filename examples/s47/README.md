# S47 合成样例（同一绑定计划）

`plan.json` 为合成已绑定计划：文字稿块、图册页与检查记录页必须引用同一批
`qualified_id`。生成图册页：

```python
import json
from tenderblueprint.typesetting.delivery import build_visual_pages, validate_bound_plan
from tenderblueprint.typesetting.album import render_main_typ, render_page_typ

plan = json.load(open("examples/s47/plan.json", encoding="utf-8"))
assert validate_bound_plan(plan)["ok"]
pages = build_visual_pages(plan, paper="16:9")
main = render_main_typ(pages, paper="16:9")
```

九页型取数：流程图取 `relations/steps`，横道取 `schedule` 结果，总平面缺图时
`site_plan.missing` 输出缺图清单；图表记录块 ID、项目变量、依据版本与摘要。
本目录仅合成数据，不含真实项目资料。
