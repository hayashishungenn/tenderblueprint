# S102 跨格式验收样稿（合成）

同源计划 `plan.json` 喂 `build_visual_pages`，Typst 与 PPTX 读同一稳定页序。
含密集施工工艺、图纸节点、横道进度、宽表对比，页数由验收脚本实测（基线 13 页量级，≥12）。

- `plan.json`：绑定计划（figures/steps/schedule/materials/defects/comparisons/site_plan）
- `profile.json`：profile v1 脱敏几何（960×540pt、边距、#RRGGBB、字体回退、网格列）
- `assets/*.svg`：三张合成示意图（无比例声明），同源被 PDF 与 PPTX 引用

仓外输出与逐页缩略图、异常页定位见 `scripts/e2e/s102_visual_qa.py` 输出目录，人工签认单列未做。
