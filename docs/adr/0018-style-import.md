# ADR-0018：style-import 将历史 Office 样式映射为 Typst profile

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 决策

1. `tenderblueprint style-import --project <dir> --source <source_id> --mode document|visual [--name imported]`。
2. 读取 ingest 生成的 `analysis/text/<source_id>/style.json`。
3. document 模式映射页面尺寸/边距、Normal/Heading 字体字号到 `data/style_profiles/<name>.json`。
4. visual 模式映射幻灯片尺寸、字体样本到 `data/visual_profiles/<name>.json`。
5. build 优先加载仓库内置 profile，其次加载项目 `data/style_profiles|visual_profiles`。
6. 只做参数映射；行距、缩进、编号、主题色、母版继承需人工复核，不承诺逐页复刻。

## 后果

- 映射结果是候选配置，不自动修改现有 document_config/visual_config。
- 缺失字体仍由 build 的字体检查阻断。
