# 2026-12-13 全仓审查修复与验证

审查基线 `f5c7a55`。13 个模块分支在独立工作树并行修复，整合分支 `codex/fix-integrate` 负责 Windows 编码、跨模块检查与合并。以下编号对应本轮 49 项发现。各行列出可复查的关键测试文件，均在 tests 下。

| 问题 | 分支后缀 | 修复与回归重点 | 关键测试 |
|---|---|---|---|
| R01、06–08 | compose | 明标双模式切换暗标单模式，编译本次入口，独立暂存、保留上版，校验包类型、摘要和全部显式模块 | test_fix_compose.py |
| R02、36–39 | accept | 每次使用独立目录，保留原目录哨兵。OCR 当前缓存与留验稿绑定。缺 Typst 不掩盖其他失败，检查暂存差异 | test_book_acceptance.py、test_s27_acceptance.py |
| R03–05、41 | export | 校对审核与交付哈希，扫描最终名称，草稿和正式记录分开，模拟磁盘与状态写入失败并回退 | test_fix_export.py |
| R09–10 | package | 拒绝损坏撤销记录、越界回退和版本错配，指针写入失败恢复原快照 | test_fix_package.py |
| R11–15 | card | 图证打包往返，拒绝悬空引用、重复卡、未审和冲突内容，防止凭状态标志绕过审核 | test_book_skill.py |
| R16–21 | req | 文件变更触发旧证据失效，保留人工驳回，阻断补遗悬空、页码冲突及版本自环，仅统计有效要求 | test_requirement_import.py、test_analysis.py、test_addendum.py |
| R22–24、42–43 | score | 来源、证据、分组封顶、整数精度和登记表类型检查。无证据草稿保留理论区间，确定分与覆盖率为零 | test_score.py、test_schema_validation.py、test_content_slice.py |
| R25–27、44–46 | type | 保留普通文本双斜线与列表序号，隔离旧资源，检查实际图册页数、文字与标题位置，按源核对混排结构 | test_document_build.py、test_visual_build.py |
| R28–29、47 | plan | 多次平移后重新核算资源，按工作日历正推核验后推，限制自由时差 | test_plan.py、test_cpm.py、test_multi_calendar.py |
| R30–31 | geo | 独立换算设施坐标，检查路缘净距与等限情形 | test_draw.py、test_geometry.py |
| R32–33、48 | bim | 分别读取 IFC 面积与体积单位，父级变换只合成一次，点云上边界归入末格 | test_ifc_model.py、test_bim_coordination.py、test_pointcloud.py |
| R34–35 | ocr | 切片缺坐标保留重复文字，恢复时核对原件和模型身份，旋转及模板参与缓存键 | test_book_ocr.py |
| R40 | integrate | Windows GBK 父环境下 UTF-8 JSON 往返及非法字节拒绝 | test_commercial_formats.py、test_book_routing.py |
| R49 | formats | MSPDI 和 XER 对明确声明的非 8 小时日历、冲突与无效日长报错，未声明时保留原兼容行为 | test_fix_formats.py |

## 交叉验证

- 主分支 db33684 本机全量收集 1370 项，1357 通过、13 跳过、0 失败、0 错误。10 项缺 Windows 符号链接权限，另 3 项分别因已装 MPXJ 依赖、缺真实 MPP 样本、缺 DWG 转换器跳过。依赖缺失路径另有模拟测试。
- 整合时 6 项用例暴露合成草稿沿用旧覆盖率预期，已修正验收脚本。无有效证据时校验覆盖率为零，理论评分区间仍为 0–100。
- 主分支复跑 K01–K07，42 件、18,822 页清册及故障恢复、私有隔离检查通过（K01/K04/K07）。48 页抽样中已有 3 页真实识别，K02/K03/K05/K06 待补识别、人工对照、盲验和视觉签认。本轮未复跑 K08。

- 独立复核后补测旧清单损坏、未登记实名 PDF、公开卡冒充私有包、候选 ID 复用和版本链分叉。整合分支七组定向回归 139 项通过。合成双模式草稿与 S20 的 15 项定向回归通过。
- [组稿契约](../composition-entry.md)说明如何使用单模式、任选模块及备份。备份只在内部保留。旧交付清单、内部记录与文件不一致时先核实归属，再向新目录发布。
- [书籍验收](../book-acceptance.md)说明真实留验的输入。四个调试页只验证真实识别返回与结构。缺少留验分组或人工稿时保持待核或阻断。旧包缺少图号定位字段时须从原卡重建。
- 发布回退覆盖可捕获的异常。未做断电恢复、真实投标交付、商业软件打开验证、整库 OCR、人工逐页签认。

## 实现依据

- Python [临时目录](https://docs.python.org/3/library/tempfile.html)、[子进程输入输出](https://docs.python.org/3/library/subprocess.html)与 [Git 暂存差异](https://git-scm.com/docs/git-diff)。
- [Typst 列表编号](https://typst.app/docs/reference/model/enum/)、[IfcOpenShell 单位换算](https://docs.ifcopenshell.org/autoapi/ifcopenshell/util/unit/index.html)与 [Shapely 几何距离](https://shapely.readthedocs.io/en/stable/reference/shapely.distance.html)。
- [MSPDI MinutesPerDay](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/minutesperday-element?view=project-client-2016) 与 [P6 CALENDAR](https://docs.oracle.com/en/industries/construction-engineering/primavera-p6-project/26/p6-xer-res/calendar-calendar-97845a.html)。
