// 页面 2：目录/章节页。页码不写死数字：page-of 用 query 取 main.typ 中各页
// metadata 锚点的实际物理页，重新编译自动更新（Typst 多遍解析收敛）。
// 新增一页时：main.typ 增加包装与锚点后，在下表增加一行 (标题, page-of(<锚点>)) 即可。
#import "../layouts.typ": *

#let page-of(label) = context {
  let hits = query(label)
  if hits.len() == 0 { "?" } else { str(hits.first().location().page()) }
}

#tb-toc-page(
  [目录],
  [内容目录],
  (
    ([封面], page-of(<pg-cover>)),
    ([章节页], page-of(<pg-section>)),
    ([工序拆解], page-of(<pg-process>)),
    ([关键指标], page-of(<pg-kpi>)),
    ([参数表], page-of(<pg-table>)),
    ([整页大图], page-of(<pg-bigimage>)),
  ),
)
