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
    ([合成招标甲屋面防水图册], page-of(<pg-cover>)),
    ([屋面防水施工方法], page-of(<pg-section>)),
    ([卷材防水工序拆解], page-of(<pg-roof-waterproof-process>)),
    ([节点与过程检查清单], page-of(<pg-roof-waterproof-node-checklist>)),
    ([交接与记录清单], page-of(<pg-roof-waterproof-record-checklist>)),
    ([成品保护检查清单], page-of(<pg-finish-protection-checklist>)),
    ([进度与待核指标], page-of(<pg-kpi>)),
    ([进度横道图（合成项目）], page-of(<pg-schedule-gantt>)),
    ([施工平面示意（非施工图）], page-of(<pg-site-schematic>)),
  ),
)
