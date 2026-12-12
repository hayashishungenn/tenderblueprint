// 图册页「内容目录」（tb-toc-page，S24 由 distill.album 编排生成）
#import "../layouts.typ": *

#let page-of(label) = context {
  let hits = query(label)
  if hits.len() == 0 { "?" } else { str(hits.first().location().page()) }
}

#tb-toc-page(
  [目录],
  [内容目录],
  (
    ([合成组稿演示项目技术标], page-of(<pg-cover>)),
    ([季节响应与记录], page-of(<pg-section-03>)),
    ([季节响应与记录], page-of(<pg-chapter-01-checklist>)),
    ([季节响应与记录（续）], page-of(<pg-chapter-01-checklist-02>)),
    ([防水与成品保护], page-of(<pg-section-06>)),
    ([防水与成品保护], page-of(<pg-chapter-02-checklist>)),
    ([防水与成品保护（续）], page-of(<pg-chapter-02-checklist-02>)),
    ([防水与成品保护（续）], page-of(<pg-chapter-02-checklist-03>)),
    ([防水与成品保护（续）], page-of(<pg-chapter-02-checklist-04>)),
    ([质量通病防治], page-of(<pg-section-11>)),
    ([质量通病防治], page-of(<pg-chapter-03-checklist>)),
    ([质量通病防治（续）], page-of(<pg-chapter-03-checklist-02>)),
  ),
)
