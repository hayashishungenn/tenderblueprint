# AntV Infographic 兼容性 PoC

公开合成数据，仅用于验证 AntV SSR 与 Typst 的兼容性。**不是生产适配器。**

## 已验证

- 5 个官方模板改写为中文 DSL，SSR 成功。
- 原始 SVG 直接嵌入 Typst：`foreignObject` 内中文标题/标签丢失，PDF 仅剩装饰数字与原生文字。
- 用 `scripts/research/antv_foreignobject_to_text.py` 后处理并移除远程字体 stylesheet 后：timeline、comparison、SWOT、hierarchy 视觉与文本检索通过；list 模板版式失败。
- 后处理 SVG 无 `foreignObject`、无外部 URL、无脚本/事件属性。

## 复现

```bash
cd examples/poc/antv
npm install --ignore-scripts
node render.cjs

cd ../../..
python scripts/research/antv_foreignobject_to_text.py \
  examples/poc/antv/out/raw/timeline.svg examples/poc/antv/svg/timeline.svg

typst compile --root . examples/poc/antv/embed.typ examples/poc/antv/out/embed.pdf
```

`out/` 为生成物，不入库；`svg/` 内为后处理后的公开合成样例。

## 限制

- 后处理按字符宽度估算换行/对齐，复杂 flex 布局与富文本会失真。
- 仅 5 个模板；12 类工程语义、长文本、窄版 A4、16:9、黑白暗标未验证。
- 不声明 AntV 已集成；细节与决策见 `docs/research/antv-infographic.md`、`docs/adr/0009-antv-infographic.md`。
