# 技能脚本

本目录不复制核心逻辑。所有确定性计算由仓库根目录的 Python 包提供：

```bash
uv run tenderblueprint doctor
uv run tenderblueprint init --project <目录>
uv run tenderblueprint status --project <目录>
uv run tenderblueprint validate --project <目录>
```

后续阶段的脚本（读标、计划、绘图、评分、PDF 检查）在对应 Phase 实现并通过测试后加入，未实现前不得在本目录放置“看起来能跑”的占位脚本。
