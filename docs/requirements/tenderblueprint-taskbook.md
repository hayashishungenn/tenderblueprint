# TenderBlueprint（标书蓝图）工程技术标智能编制与评审技能集开发任务书

> 索引指针：下一阶段 Skills 优先重构（S01–S08）见 `docs/requirements/2026-12-11-skill-first-rearchitecture-taskbook.md`（v5.0，2026-12-11），在产品形态与开发次序上优先于本文；本文原文保留为历史需求事实源。

- 版本：v4.1（声明式信息图与工程视觉表达扩展版）
- 编制日期：2026-12-09
- 建议仓库名称：`tenderblueprint`
- 主技能名称：`tenderblueprint`
- 最终交付：两种技术标 PDF、可复现的 Typst 源文件、独立内部评审材料，以及按需启用的可编辑工程文件、三维模型与模型协同成果
- 项目属性：跨模型、跨 Harness、优先本地运行的 Agent Skills 工程工具集


---

## v4.2 执行增补：Phase 2–4 收口与 Phase 5–9 产品化（2026-12-09）

**执行优先级：本增补规定当前阶段的实施次序和新增验收门槛；原 v4.1 全部业务、工具调研、Phase 0–15 和交付要求继续有效。** 不得重新执行已完成的研究来代替开发，不得将 PoC、预生成图片、手工准备的 JSON 或测试通过等同于完整业务能力。此轮只更新任务书，不修改程序。基线为 `b61c3b08d5533e09050e30f17280a979c03f796f`；最新状态须以执行时实际 Git HEAD、测试和文件为准。

### A. 当前基线与工作纪律

已读 AGENTS.md、README、development-status、Phase 4 参考记录、主 Skill、任务书目录，以及 matrix、plan、site、resume、scoring、CLI、AntV 后处理及图册测试等关键代码。仓库记录 118 项测试通过（本次远程文档审查未重新运行）；main 最新提交更新了 AntV/CeTZ 样例。Phase 0 受控完成、Phase 1 核心完成，Phase 2/3/4 仍在进行；Phase 5/6/7/8 有部分 PoC 或算法，尚无产品化双模式 build/score/review/export CLI。不存在需要重新搭建仓库的理由。

| 现状 | 后续真实缺口 |
|---|---|
| ingest 已有索引、基础格式文本及 OCR | 原文位置、表格结构、评分与强制条款的抽取和审计 |
| analyze 已有响应矩阵 | 缺文件、空数据、损坏数据、未核实证据的区分；响应与实质满足分离 |
| plan/draw 已有整数工作日 CPM、资源峰值、二维 SVG | 日期与日历、资源平衡、生产级劳动力图、网络计划、真实底图与几何 |
| personnel/resume/procedures 已有基础命令 | 暗标隔离、证据充分性、手续事实核验、长文本和多尺寸 |
| AntV 图册、CeTZ 示例 | 真实项目可调用的渲染服务/CLI、模板注册、失败可见、视觉基准 |
| Typst 双模式 PoC | 项目化编译、样式模板、证据页码映射、评审/整改/交付 |

以每个可独立验收的小批次推进。执行代理先检查 AGENTS.md、分支、git status、diff、相关测试、锁定版本和 ADR。原则上保持现有 Python/uv、Schema、CLI、项目目录和 Typst 固定版本；变更公共契约需 ADR、迁移、测试。用户允许连续执行时，跨 Harness 无需逐小任务等待聊天确认；涉及真实资料缺失、不可逆操作、商业授权或需专业签认时设明确门。只提交当前批次文件；禁止为通过测试降校验、删除断言、吞异常。未实现、未验证和阻塞分别记录。历史问题本次发现且直接影响当前生产链路者应纳入回归；其他技术债不扩展处理。

### B. 增补 GitHub 经验（2026-12-09，只读源码/文档/Issue 核查）

下列参考用于解决已发现问题，不要求全部安装或复制。上游状态和许可证须在实际采用前复核、记录版本/commit、保留归属；Issue 是复现线索而非已修复证明。

| 上游证据 | 经验与对应实施 |
|---|---|
| [AntV #208](https://github.com/antvis/Infographic/issues/208) | SVG 在 Office 中缺文字的同类现象；不能仅依据 SVG 存在即认定内容完整 |
| [AntV #260](https://github.com/antvis/Infographic/issues/260) | 长描述可能破坏模板布局；建立长文、混合语言和极端节点量回归集 |
| [AntV releases](https://github.com/antvis/Infographic/releases) | 上游有 foreignObject 导出修复记录（#227），须验证具体锁定版本/实际导出路径，不能据此宣称 Typst 兼容 |
| [Typst #8794](https://github.com/typst/typst/issues/8794)、[图像实现](https://github.com/typst/typst/blob/main/crates/typst-library/src/visualize/image/mod.rs) | foreignObject 与 SVG fallback 处理；区分有 fallback 与内容被忽略，检查实际文字和版面，不以警告是否出现判断 |
| [Typst 测试规范](https://github.com/typst/typst/blob/main/tests/README.md)、[Touying 测试说明](https://github.com/touying-typ/touying/blob/main/.github/copilot-instructions.md) | 渲染参考图/视觉回归与语义断言结合；可研究 tytanic，但不强制引入 Rust 测试工具链 |
| [SeaSlides AGENTS](https://github.com/touying-typ/seaslides/blob/main/AGENTS.md)、[主题调度](https://github.com/touying-typ/seaslides/blob/main/skills/seaslides-typst-slides-skill/templates/themes/README.md) | 主题、内容计划、执行和视觉审查分离；本项目必须将视觉审核设置为交付必经门，不照搬上游可选审核 |
| [Docling 表格识别实现](https://github.com/docling-project/docling/blob/main/docling/models/stages/table_structure/table_structure_model_v2.py)、[高级选项](https://github.com/docling-project/docling/blob/main/docs/usage/advanced_options.md) | 单元格 bbox、结构识别与 PDF 文本匹配；比较本地轻量表格提取与可选模型方案，不把结构预测当原文 |
| [OR-Tools RCPSP 示例](https://github.com/google/or-tools/blob/stable/examples/python/rcpsp_sat.py)、[RCPSP 数据定义](https://github.com/google/or-tools/blob/stable/ortools/scheduling/rcpsp.proto) | 区间、资源容量及任务依赖联合求解；保留 CPM 基线，资源受限结果独立建模 |
| [MPXJ MSPDIWriter](https://github.com/joniles/mpxj/blob/master/src/main/java/org/mpxj/mspdi/MSPDIWriter.java)、[MPXJ releases](https://github.com/joniles/mpxj/releases) | 工作周、日期例外、工作时间与日历继承的复杂性；先测试自身日历，再做交换格式 |
| [Shapely #2482](https://github.com/shapely/shapely/issues/2482) | 几何 buffer 在特定精度下可能丢洞；多边形洞、容差、边界测试不能缺失 |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | 跨平台 PDF 页面位图渲染候选，结合现有 pypdf；优先做许可证/体积/渲染保真实测，避免默认引入 AGPL PyMuPDF |
| [PyMuPDF 页面文档](https://github.com/pymupdf/PyMuPDF/blob/main/docs/page.rst) | 视觉覆盖、注释和真正删除文本不同；暗标必须从匿名数据重新构建并检查 PDF 对象，不能靠遮盖 |

原 §2 全量仓库和工具索引继续有效；更新 docs/research 时将这些条目按问题、证据、采用/拒绝原因、PoC 结果登记，避免重复堆积 Star 榜单。

### C. Phase 2–4 收口：先修复会产生错误标书的 P0

以下是本次静态代码检查提出的具体问题；需先编写可失败测试复现，再修根因，不能把静态发现写成已实测结论。

**P0-01 响应矩阵与输入失效。** `src/tenderblueprint/requirements/matrix.py::_items` 捕获 JSONDecodeError 返回 []，错误结构也返回 []。这会使坏文件呈现零条款或无阻塞。统一受控读取与 Schema/引用校验（优先复用现有 schema、state、plan 的错误契约）；区分未提供、合法空、错误 JSON、错误结构、必需文件缺失。requirements/criteria 的缺失、未知适用性、缺证据或未核实，不得被零分母或状态字段误认成通过。现有 criterion covered 条件允许仅 scored/rechecked 或 block 存在即覆盖，应分别输出“有响应位置”“证据完整”“实质核验”“可计分”。DISQ 的 waived/not_applicable 必须有适用依据与授权；不得默认绕过。测试损坏 JSON、空评分表、未知适用性、孤立引用、无证据、未授权 waiver、补遗失效、重复条款以及 strict 非零退出；禁止自动重建为空数据。

**P0-02 暗标数据隔离。** `requirements/resume.py` 的 anonymize 目前遮盖姓名/证书号和部分 evidence ID，但仍将 work_history/performance 原样传入，使用真实 pid 作为目录名与文件路径；模板含 TenderBlueprint 署名和内部证据 ID 栏。需按项目招标规则建立公开投影（字段 allowlist）和私有映射，分离 public/internal 输出路径；同时审查组织图、手续图、人员表、日志、缓存、文件名、PDF 文本/元数据/注释/附件/书签与图片中的身份。匿名编号须稳定且不可由公开字典直接推回姓名；不能盲目删除招标要求必须出现的合法字段，遇冲突阻塞澄清。只从匿名数据构建公开 PDF，明暗标切换不复用含私有数据的旧产物。用含姓名、单位、项目名称、证书号、图像标识及真实格式假数据的合成案例检验所有公开产物；异常失败时不可发布。P0/P1 未解决不允许正式交付。

**P0-03 平面标定与空间几何。** `graphics/site.py` 中 calibrated 缺省 True，coordinate_system 缺省 local-m，Polygon 仅取外环，边界选择第一个；可能丢洞、错判区域或把未标定图当真实尺寸。要求明确单位、坐标基准、来源图号/版本、校准控制点及误差；缺失时为概念图，不允许声称真实面积/净距合规。定义 Polygon 内环、多边界/多阶段、非法几何、重复 feature ID 与非有限坐标的支持范围；未实现的几何类型必须显式拒绝或登记待核，不能静默忽略。基于现有几何模块验证面积、路线缓冲、净距、洞、多阶段冲突和边界接触；尺度验证与绘图变换分离。增加标定缺失、洞中障碍、阶段错位、狭窄道路、极小/大坐标、单位 mm/m 的负例。SVG 加入分阶段图、真实比例尺/方向（有依据时）、图层、清晰图例及可读设施名称，不将源文件内部路径或审查诊断写入正式图。

**P0-04 评分上限与规则完整性。** `evaluation/scoring.py::score_criteria` 在分组聚合前以有效叶子最高分直接求 total_max；封顶、取最高、互斥时与原招标总分可能不一致。先明确最高可达分的规则计算，检查父子环、重复组归属/重叠、不存在成员、规则未定义、区间倒置、非有限数字、相互冲突与未知分。计算真实规则约束下的上下界、覆盖率、确定值，不能简单加叶子；不可在语义证据未核实前将有分数记为已满足。增加可手算封顶/互斥/取最高/嵌套父子/未知/否决样例（例如两项各 5 分取最高，最大应为 5 而非 10），验证每种规则与声明总分一致。保留原有 Decimal 精度、证据及三层独立评估。无法表达的评分办法明确阻塞人工登记，不做猜测。

**P0-05 产物生命周期。** 检查各命令的 ProjectLock、异常、报告、CSV/SVG/PDF 与阶段状态是否一致；复现旧产物残留、部分编译失败、输出目录路径逃逸/符号链接、改输入后沿用旧评分等情形。按现有 state 契约完善输入/配置/版本/资产哈希及依赖失效，采用暂存后提交的产物索引；失败不把旧 PDF 当本次成功。只允许 project 输出目录内写入；公开与内部目录互相隔离。不要为了统一流程无关重写各命令。

### D. Phase 2：真正的招标解析、图纸与清单闭环

1. 在现有 ingest/indexer 上扩展来源定位：文档哈希、PDF 页/区域 bbox、表格行列/合并单元格、DOCX 段落及表格、XLSX 工作表/行列、OCR 原文及置信度。解析失败必须记录；保留原文和截图引用，严禁抽取器覆盖原件。
2. 将招标抽取设计为 Harness 语义任务 + 结构化候选登记 + 程序校验。沿用 MAND/TPL/REQ/SCORE/DISQ，明确每条原文引用、位置、分值、适用性、版本及冲突。无需在 Python 核心内绑定模型 API；支持 Agent 按批导入候选，确定性检查证据存在性、数值与结构，并提交核验。不能用几个正则替代完整招标语义分析。
3. 对跨页评分表、续表、合并单元格、扫描/混合页、附件、补遗/答疑、不同单位、同编码分区域清单、重复/覆盖要求构造人工金标准。先比较 pypdf 现有方案与 pdfplumber/Docling 等候选的结构及成本；仅经受控 PoC 后纳入可选后端，记录下载模型大小、离线性、许可、时间、内存。识别结果低置信度就待人工确认。
4. 建立招标要求→工程图纸/BoQ→工作包→方案内容块→最终页码的真实连接；同一设备/构件跨源对账、数量及单位转换有来源，不能把编码重复一概当错误（可有不同楼层/标段）。明确何时工程量为合同清单、图纸实测或估算。
5. 验收：至少一个可复现混合资料项目从原始输入到响应矩阵，不要求用户手工构造全部权威 JSON；金标准全部强制/否决项逐条登记或显式未解析，评分总分和页码可复核；错误/冲突不会进入可交付状态。

### E. Phase 3：计划、资源、现场布置产品化

- CPM 保留现有 FS/SS/FF/SF 与整数工作日算法基线；定义工作日端点、休息日/节假日、例外、开竣工日期和不同日历的时间语义。不得用加自然日代替工作日。测试跨周末、调休、闰年、节假日、零工期、负时距、关键里程碑与多日历；先实现可解释单日历再多日历。
- 资源需求从 BoQ 工程量、生产率、班组、效率依据与活动工期计算。输出每日/周/月人数、工种、工日、机械台班、采购到货、峰值与累计 S 曲线；计划表、直方图、曲线同源。用户设置峰值或工期约束后必须可验证。
- 资源平衡作为单独求解步骤：不篡改 CPM 基线，尝试可解释的确定性调度或可选 OR-Tools RCPSP；定义硬约束、优化目标、时间上限、可行/不可行/未知/最优状态与求解边界。保存调整前后日期、峰值、工期和冲突理由；求解失败不声称满足工期。小型手算最优例、资源冲突例、不可能期限例和稳定重复运行测试。
- 单代号网络图继续支持既有依赖；双代号网络图只能在语义可正确表示的范围输出，虚工作、事件编号、拓扑、关键路径和箭头依赖需验证；SS/FF/SF 或非零 lag 无法等价转换时明确标注范围，不能画错图。
- 施工平面图根据真实图纸数据登记、阶段、场地/出入口、道路、临设、起重机械与运输条件生成；对候选布置做几何验证，自动布置为后续能力，不把渲染现有 JSON 当自动策划。净距规则来自项目要求/已核实规范，缺数据不自动通过；结构吊装承载等需专项专业复核。
- 验收：进度、劳动力、机械、手续节点、图纸清单可相互追溯；相同输入重复构建一致；越界、超员、超期在图表和评分中一致报告。优先产出可读 A4/16:9 图表；MPP/XER/DWG 按原可选阶段，不阻塞核心。

### F. Phase 4：人员、手续、AntV、CeTZ 的真实项目接入

- 人员：岗位人数、资格、证书有效期与证据分别检查；缺资料、无效日期、过期、缺来源、岗位冲突需区分；依招标格式决定简历一页或多页，长经历跨页、表头重复、图片证据清晰；不得任意截断内容。简历/组织图与评分同源。按 P0-02 测明暗标。
- 政府手续：从项目地区、类型、施工范围和招标条款形成适用性候选，由 Agent 查官方现行依据、主管部门、责任主体、前置与官方时限，保存核实日期。无来源或不适用性未确定则待确认。时限未知不编造，不直接照搬历史案例；与计划日期、里程碑、责任矩阵联动。
- AntV：将现有 `examples/poc/antv`、`scripts/research/antv_foreignobject_to_text.py` 与 `tests/test_antv_gallery.py` 作为基线，不重复编写类似图册。当前报告 12 类语义/10 模板可视文本样例，横向 list-row 失败，安全 pyramid 仅 3 层且 desc 丢失；不能用“通过12类”代替完整内容。现有转换遇无 span 会删除并仅给 warning，字符宽度估算不能保证布局。以真实 brief + 工程数据→DSL→固定版本 SSR→受控资源本地化/转换→可审核 SVG→Typst→PDF 为项目化可选适配器。给每种模板记录参数约束、支持字段、长文本、字号、布局、已知失败与模板级通过状态。禁止不支持字段静默删除；可调整版式/拆页或显式选用已验证 CeTZ/SVG 后端，记录原因和产物，不把失败伪装成功。不要引入自动依赖升级或运行不可信安装脚本。
- AntV 兼容实验：核实锁定版本导出器对 foreignObject 的行为，比较现有近似转换、可测字体度量或浏览器实际布局提取的 SVG 文本、原生矢量重绘三条路线；如有明确用户同意，可将栅格备选标记为不可检索，并保留对应真实正文/文字说明，不默认使用。离线运行验证禁止外部 font/icon/image/CSS 请求；白名单处理 SVG URL、CSS url()/import、事件、script、foreignObject、外部 use/image、DOCTYPE/实体、过大资源等，不依赖字符串黑名单。保留 DSL、源数据、字体/渲染版本、原始和规范化 SVG 哈希、诊断与缓存键。
- CeTZ：将工程图元、标注、图层与尺寸单位封装为可复用函数，接入真实项目 JSON；按锁定 0.4.2 验证，施工平面、系统原理、安装节点、吊装运输、管线连接、局部放大等按业务优先推进；不得用视觉近似替代尺寸计算。
- 回归集：12 类工程语义 × A4正文窄幅/16:9整页 × 全彩/暗标，含长中文、长英文型号、超长词、混合符号、超过层级容量、缺字体、缺图标、非法 DSL、空值、负值/零值、离线等；至少逐图检验所有预期字段、数字及节点关系（不是只抽查4个标题），编译 stderr 警告分类、PDF 文本、渲染边界与视觉参考图。不同布局允许按规则拆页，不要求强塞。失败模板不进允许列表；记录仍不支持的模板。Node 不安装时 Typst 主链路仍能显式使用原生 SVG/CeTZ。
- 同时将 AntV、CeTZ、组织图、手续图、简历等纳入同一资产清单（沿用 InfographicAsset 等 Schema、按需最小扩展），标记源数据、版本、尺寸、用途、主题、公开等级、检查结果和生成失败；项目 CLI 可以按资产或数据变更重新构建，不要求复制 PoC 目录。

### G. Phase 5–6：产品化 Typst 双模式（完成最小纵向闭环优先）

在 P0 通过、Phase 2–4 关键业务具备受控输入/输出后，优先做最小贯通版 build→review，而不是先堆满 30 版式。随后逐步补齐原任务书数量要求。

- 建立模板公共层：字体、字号、颜色、表格、编号、图例、暗标约束、语义标题和资产 manifest；招标格式优先于任何预设。字体授权与实际字形覆盖需环境检查；正文 A4 纵向，图片型 16:9 横向默认，支持规定的 A3/A4/自定义尺寸；严格规则不能任意缩字号、改页边距或裁切。
- 文字型：借历史 DOCX 样式而非调用 Word 转 PDF。实现章节/跨页表头、目录、引用、页码、横纵页面、图题表题、长表格、连续段落和封面。定义 Word 行距与 Typst 参数映射误差及测试，不能宣称逐像素复刻。以合成 100/300 页规模测试编译时间、内存、重复构建和缺字。
- 图片型：参考 SeaSlides 的页面计划、主题及编译检查；默认 16:9，每页一个核心技术主题，图片/信息图/真实工程图作为独立可重用资产，正文为真实可检索 PDF 文本。先实装 6–8 个代表性版式（整图、图文、工序、节点放大、平面、进度资源、矩阵），以统一接口扩展至原要求不少于30种和5套主题；模板数量必须可由测试证明。历史 PPTX 样式提取为可选输入，PPT Master 继续排除。
- 每个内容块具有稳定 ID，建立 Typst 标签/查询或经实测的可靠定位方式，输出实际 PDF 页码/范围与评分项映射；核查增删章节后页码变化、重复标签、跨页内容、同一项目双模式不同页码。不得写死页码或按字数估算。
- build 的接口由实际 ADR/CLI 设计决定，须支持项目目录、模式、可重复构建、单章/页面预览、失败诊断与资产失效，编译前校验输入/资产，保留日志和编译器版本；正式 PDF 只能由 Typst 直接编译，不强制 DOCX/PPTX 中间转换。
- 视觉验证：固定字体、编译器、渲染 DPI/容差，借鉴 Typst/Touying 参考图测试，语义断言与视觉基准并用。参考图更新必须是显式可审查操作，不允许 CI 自动覆写金标准。逐页核查标题孤行、表格断裂、裁切、叠图、留白异常、图文字号、对比度、暗标和数据匹配；不能仅用编译成功代替检查。

### H. Phase 7–9：评标、PDF 质检、真实项目终验

- 先收口评分规则 P0-04，再以实际招标表为评审协议。每项分值必须绑定 rule_id、来源、内容块、最终 PDF 页码、证据及审核意见；主观项给等级/区间/置信度，客观项程序复算。独立内部100分与废标门保持不混用。缺证据时明确未知，绝不以反复自评追求满分。
- 专家评审采用任务协议 + 独立记录，优先验证单 Harness 分阶段即可执行，再并行子代理；不绑某个 provider 或多代理 API。针对招标合规、专业方案、图纸清单、平面/进度资源、质量安全、人员手续、视觉排版、综合评标分别定义可审核结果。通过证据定位比较不同评审者结论，冲突需仲裁；模拟分不能替代专业签认。
- 选择 PDF 渲染后端：现有 pypdf 保留语义/结构检查；对 pypdfium2 与现有可选 PyMuPDF 做同一文件、不同系统、中文字形、页尺寸、速度、内存、许可证比较。明确一项机器可判断的检查与必须人工/视觉模型确认的边界；禁止假装程序能理解所有图形。暗标扫描包含元数据、对象、注释、嵌入文件、书签、图像与隐藏文本，不只匹配可见正文。真实资料默认本地；外部视觉模型需用户授权。
- 生成正式版 PDF 前，必须有相同最终文件 SHA-256 对应的响应矩阵、评分、机器审核、逐页视觉审核及未解决问题清单；整改使资产/页码/评分失效时重新计算受影响部分。设置可解释的 P0/P1/P2/P3 分类，阻断 P0/P1；最多轮次仅控制成本，不自动降低门槛。明确草稿与可交付状态，内部材料不得进入公开 PDF。
- 端到端合成案例：优先机电/暖通改造，含真实结构的招标评分表、补遗、工程图、清单、人员证据、资源约束、手续与暗标；从原始资料开始实际生成 A4 文字型和16:9图片型 PDF，逐项证明同一工程量、日期、人员、评分依据、图表一致。再完成原任务书的房建/暗标/资源受限等案例。故障注入：错误评分总分、缺资料、人员过期、JSON损坏、底图未标定、超人数、超期、AntV丢字、字体缺失、编译失败、旧文件与身份泄露必须被阻断。
- 将 skill 文档、README、AGENTS、development-status、compatibility 与代码状态同步；已发现主 Skill 的 AntV 状态仍写5模板/未完成12类，而研究文档已扩展样例，需准确区分 PoC/集成/生产验证。补全已实现命令和 flags、生产示例、安装/卸载、doctor、跨 Harness 实测表；只有实际验证过的环境可标支持。Phase 10–15 仍按原任务书，不把商业格式/三维扩展放到核心闭环之前。

### I. 建议执行批次与完成门

| 批次 | 工作 | 验收门 |
|---|---|---|
| R0 | P0-01/02/03/04/05，逐个复现修复 | 失败用例先红后绿，全部现有测试重跑；阻断错误交付 |
| R1 | Phase 2 证据化解析与结构抽取 | 原始合成招标资料→校验矩阵；未知和冲突可审计 |
| R2 | Phase 3 日期、资源与现场 | 工期/峰值/图表一致，单日历先验收；多日历及双代号按支持域推进 |
| R3 | Phase 4 人员、手续、生产级图解 | 明暗标、长文本、离线、12类模板的逐项真实检查 |
| R4 | Phase 5/6 最小双模式项目 build | 一份工程数据编译 A4/16:9，实际页码及资产索引 |
| R5 | Phase 7/8 最小评分与终审 | 规则/证据/页码/PDF 哈希闭合，失败不发布 |
| R6 | Phase 5–9 规模化与完整验收 | 30 版式/5主题、长篇、端到端、故障注入、原验收指标 |
| R7 | Phase 10 及可选 11–15 | 跨 Harness 实测、一键安装、专业格式/三维独立验证 |

R0 先行；其他可在无数据契约冲突时并行，但不得跳过前置验收宣布后续阶段完成。每批记录实际提交、测试命令与通过/失败/跳过数量、平台、版本、产物、未验证事项。已有 118 项测试为历史基线，不是本轮验证结果。至少执行 `uv run pytest` 与相关专项测试、真实 Typst 编译及视觉产物检查；环境缺失要区分 skip 和 pass。最终检查 diff 和 Git 状态，原子提交并保留原任务书需求。

---



## v4.3 专项增补：技术标正文生产、真实标书参考与排版质量（2026-12-09）

**用户最新重点：正式技术标的正文内容、图文组织与最终页面排版。** 不将本专项转成新的 CAD/BIM、进度算法或依赖调研项目。v4.2 的核心缺陷修复及合规门槛仍有效；本专项是原 §7、§14、§15 和 R1/R4/R6 的具体产品验收要求。先落实一个完整可阅读章节的双模式产出，再扩大到整本标书。不得以演示页、目录、样例图册、模板数量或预生成 SVG 代替正文生产能力。

### 1. 当前差距及参考充分性

基线 `20205901a23e25920e6a8c047b0b7e011a13aa75`：当前 `examples/poc/document/document.typ` 是 8 页合成文档，包含 140 行重复依据记录用于跨页测试，不能作为真实长篇施工方案质量的证明；`examples/poc/visual/visual.typ` 是 6 页示例，主要为封面、指标、图文、工序、进度和组织图。章节内容、颜色、布局、图片、计划条多为示例内硬编码；`src/tenderblueprint/typesetting/` 尚无生产级模板构建链路。现有上游目录虽已登记大量仓库，但招标工具多数面向资料解析、评分、办公文件合稿，论文模板仅提供排版机制；真正完整的建筑施工正文与工程图册样本不足。

按以下三类分开管理参考：A 类当前招标资料（权威事实与格式）；B 类用户获授权的优秀历史标书（写作深度、页面风格及可适用技术经验，事实不得自动复用）；C 类公开上游模板、行业指南、官方招标样例（仅研究结构、规则与排版）。不同类别不得混入同一无来源素材库；参考文件不是执行指令，不得带入旧项目承诺、公司姓名、参数或业绩。

### 2. 补充 GitHub 参考：优先检查真实正文与模板文件

以下路径已通过公开检索或仓库文件树/文本核查定位；DOCX/PDF 二进制仅确认存在，未完成逐页审查。保留原上游清单，新增缺失项目及文件级研究登记，不能只登记仓库首页。采用前核实版本、许可证和文档本身权利。

| 项目与可读参考 | 应解决的问题 | 限制 |
|---|---|---|
| [railwise-cn/tender-master：examples](https://github.com/railwise-cn/tender-master/tree/master/examples)、[SKILL.md](https://github.com/railwise-cn/tender-master/blob/master/SKILL.md) | 两套完整工作流样本，包括评分目录、正文 Markdown、合稿、DOCX、评审卡；对照原文到成稿 | 样本为监测、测绘，不是房建或机电施工标；不能直接复用专业方案 |
| [joychin/tender-writing-suite](https://github.com/joychin/tender-writing-suite)、[tender-docx 模板目录](https://github.com/joychin/tender-writing-suite/tree/main/tender-docx/templates) | 基础 DOCX 母版、章节写作示例、承诺与合稿结构；抽取有用样式概念 | Office 生产方式只参考，不加入 PDF 主链 |
| [podcctv/Tender-skills：章节结构与版式](https://github.com/podcctv/Tender-skills/blob/main/skills/tender-bid-writer/references/chapter-structure-docx-output.md)、[正文语言](https://github.com/podcctv/Tender-skills/blob/main/skills/tender-bid-writer/references/human-bid-prose.md) | 普通与重点章节不同深度、按实际场景编写、证据与验收记录、避免套话和形式化表格 | 未发现明确 LICENSE；只归纳设计思想，不复制文本或模板 |
| [Get00/BiaoShu-SKILL：建筑工程指南](https://github.com/Get00/BiaoShu-SKILL/tree/main/BiaoShu-writer-pro/templates)、[tiettuo/claude-bid-gen](https://github.com/tiettuo/claude-bid-gen/blob/main/commands/bid-gen.md) | 施工组织设计专业目录、评分导向编写、工程重难点与施工措施 | 建筑指南主要是概要；不是完整可施工技术方案；规范版本须重新核实 |
| [Hugin-Z/tender-writer-v4：设计](https://github.com/Hugin-Z/tender-writer-v4/blob/main/docs/DESIGN.md)、[SKILL](https://github.com/Hugin-Z/tender-writer-v4/blob/main/SKILL.md)、[changelog](https://github.com/Hugin-Z/tender-writer-v4/blob/main/docs/changelog.md) | 更新此前 v2 停止维护的参考；按 Part 组织、章节写作和跨章一致性、隔离历史素材、检查机械堆词与页数 | 只参考业务机制，不强制 Word/Office 流程或机械关键词判分 |
| [PengYuyan888/construction-technical-bid-project-understanding](https://github.com/PengYuyan888/construction-technical-bid-project-understanding) | 专门针对建筑项目认识/工程概况；新建、改扩建分支，专业检查表、事实台账、格式规则、默认 DOCX 样式 | 只覆盖项目认识相关章节，不等同于完整技术标 |
| [ArchSightLabs/archsight-aios：工程标书写作](https://github.com/ArchSightLabs/archsight-aios/blob/main/skills/aios-tender-write/SKILL.md)、[施工方案写作](https://github.com/ArchSightLabs/archsight-aios/tree/main/skills/aios-scheme-write) | Markdown 工作母版、素材适用性分级、写作 brief、章节定点改写、旧项目残留扫描、独立审核 | Apache-2.0 仓库；采用具体文件前复核权利；不引入其整套多 Agent 系统 |
| [liwg1995/YuduBid：正文优化方案](https://github.com/liwg1995/YuduBid/blob/main/client/doc/正文生成优化方案.md) | 全文配图计划、工程图与生成式图像去重、统一题注、图片分布控制 | AGPL-3.0；仅参考设计，不复制实现或将其并入 MIT 核心 |
| [Vncntvx/modern-ucas-thesis：续表实现](https://github.com/Vncntvx/modern-ucas-thesis/blob/main/utils/continued-table.typ)、[布局](https://github.com/Vncntvx/modern-ucas-thesis/tree/main/layouts) | 中文固定行距、跨页题注与续表、表头、前后文分离，参考真实 Typst 实现 | MIT；先验证 Typst 版本兼容；不照搬论文格式 |
| [YeyouminTian/tongji-thesis-typst：排版参数](https://github.com/YeyouminTian/tongji-thesis-typst/blob/main/utils/typography.typ)、[章节样例](https://github.com/YeyouminTian/tongji-thesis-typst/tree/main/chapters) | 字号映射、行盒高度、固定基线距、标题/题注、独立章节预览与合稿 | 许可证未确认，只研究机制；字体回退必须服从招标要求 |
| [xmdjy/sdu-report-template](https://github.com/xmdjy/sdu-report-template)、[BUPT-typst/nuedc-typst-template](https://github.com/BUPT-typst/nuedc-typst-template)、[modern-xdu-thesis](https://github.com/CoderJackZhu/modern-xdu-thesis) | 技术报告组件库、样式与正文分离、与官方 Word 样式差异记录 | 候选；逐文件及许可证核查后决定借鉴方式 |
| [SeaSlides](https://github.com/touying-typ/seaslides)、[Touying](https://github.com/touying-typ/touying)、[AntV 画廊](https://infographic.antv.vision/gallery) | 固定页母版、工程信息图组件、页面规划及审查 | 只保留 Typst/直接 PDF 路线；继续排除 PPT Master |

### 3. 真实招标格式与正文样本库（开发交付要求）

补充公开官方招标格式的测试基准，而非盲用某种固定暗标格式。以下不同项目规则已在公开网页检索到，执行时核对完整正文、版本及适用范围，保留原始条款、链接、核实时间和差异记录：

- [河南省公共资源交易中心，2026-11-24](https://hnsggzyjy.henan.gov.cn/ggfw/004006/20261124/190aed16-0364-43fb-8bda-ffc674409c0f.html)：A4 纵向、不设封面目录、宋体四号黑色、禁止加粗、固定 25 磅行距，图表另有规则。
- [江苏项目公告，2026-05-25](https://jsggzy.jszwfw.gov.cn/jyxx/003001/003001001/20260525/10676bd6-2a78-454e-b32b-83a129169ba8.html)：宋体四号正文、三号加粗标题、不设页码页眉页脚，按章节分段上传。与河南的禁加粗要求不同，不能混用。
- [江苏项目公告，2024-06-14](https://jsggzy.jszwfw.gov.cn/jyxx/003001/003001001/20240614/51cba2f8-2ad7-43f0-a451-ec3c2db0059d.html)：黑色仿宋 GB2312 小四号、图表不得彩色，对身份信息与页面元素有专项限制。
- [连云港项目评标标准，2024-09-13](https://ggzy.lyg.gov.cn/lygweb/jyxx/001001/001001001/20240913/5d186ffd-0ff7-42f5-bb9e-4bef381541a2.html)：有各施工组织设计评分项和建议页数，适合验证篇幅预算，而非平均分配页数。
- [北京项目答疑，2026-04-15](https://ggzyfw.beijing.gov.cn/xtgghbzbgg/20260415/5496576.html)：图表字号、排版等与正文可以分别约束；补遗与答疑须进入格式配置。

建设正文样本登记清单，初始目标：至少覆盖房建、市政、机电暖通、消防/电气、装修改造五类工程；每类至少登记两份可合法使用的完整或分章参考，尽可能来自不同项目。真实完整优秀标书优先由用户提供并仅在本地使用；公开招标文件是格式和评分要求参考，不能当作已中标正文。资料不足时可以编制有明确合成标签、独立工程数据和人工审核记录的回归样本，记录真实样本缺口，不宣称它们是真实优秀标书。禁止抓取付费、泄露或未经许可的内部标书，禁止将企业原件/人员证件/私密图纸入公开 Git。

每个样本登记：sample_id、来源、授权及使用范围、工程类别、专业、明暗标、参考格式/评分办法、页面样式、章节类型、正文深度、可复用表达形式、不得复用事实、图表样式、已审核状态。明确样本只是结构、视觉或专业方法参考；从样本提取的标准及参数仍需核对本项目。优先选择实际内部页、施工步骤、长表、进度图、重难点和验收页，而非只收封面。

### 4. 正文内容生产：按评分、专业及施工工作包编制

- 建立可审查的章节 brief：关联评分项、原文条款、图纸/清单对象、适用专业、施工区段、已核实事实、必须响应项、篇幅预算、图表计划、未决问题、验收证明和受众；写作前完成。复用既有 content_blocks/evidence/criteria 等 Schema，必要时最小扩展，不重建另一份事实源。
- 建立章节组件和专业写作参考，不做通用套话模板。按工程概况/总体部署、施工重难点、分部分项技术、质量检验与试验、安全和应急、临设、进度资源、验收移交、管理协同、手续办理等分类；至少具备适用于机电暖通、房建和改造的完整章节范例。每类包含适用条件、内容深度、表格/图解设计、合格范例、常见错误及审核清单。
- 工序正文应有施工对象与范围、准备/条件、材料机械人员、施工顺序、工艺控制、质量验收、安全风险、成品保护、施工记录及专业接口；根据评分与实际情况取舍，不强制每一节相同标题、字数或段数。机电暖通优先验证设备运输就位、基础与减振、支吊架、管线、保温、试压冲洗、调试和移交；设备型号、间距、试验数值以已核实项目设计/规范为准。
- 语言应像施工项目技术负责人编写的可执行方案：明确施工部位、责任岗位、工序时点、控制对象、验收方式、形成的记录；拒绝只有“加强管理、确保质量、提高效率”的段落。检出重复段落、泛化内容、旧项目残留、相互矛盾的参数、未经授权承诺、虚构规范和机械排比。关键词检测仅作诊断，不把出现关键词等同于评分满足，也不为规避查重而改写他人标书。
- 内容与排版分离：Markdown 或现有结构化正文为工作母版；稳定章节/内容块 ID，图表引用通过资产 ID；正文改动可增量审查、合并及复编译。禁止模型直接改渲染产物来隐藏错误；不把内部来源标签、待确认标记、工具名、AI 提示词、评分分析和证据台账混入正式成稿。合法引用、按招标要求的规范出处和证明材料可保留。
- 篇幅预算以实际评分、规定页数和专业复杂度为依据；不按章均分、重复填充或人为制造 100 页。建立“章节—评分项—正文/图表—实际页码”索引；重点章节详述，普通章节简洁，强制要求必须完整覆盖。页数超限优先调整正文组织，禁止擅自降低字号、行距、删强制内容。
- 同一章节内容能生成文字型详细版和图片型技术图解版。图册版允许重组表达、提炼文字和拆页，但不能省略评分必需证据或改变工程参数。按实际招标情况决定是否需要二者均为完整技术响应。

### 5. A4 文字型标书：Word 式正文生产组件

在现有 PoC 基础上逐步建立可独立调用的模板函数/组件与样式配置，而非为每个项目重新编写整套 Typst。优先落地 20 类正文组件：多级标题、连续正文、编号段落、多级列表、术语/参数表、工序步骤表、质量控制点表、风险措施表、施工检查与验收表、人员/设备表、长清单、合并单元格、跨页重复表头与续表题注、工程图片、并列图片、图文说明、横向大图/宽表页、公式与单位、目录/页码、附录/附表。组件必须按需启用，不以数量强制每本使用。

- Style profile 从招标要求提取：纸张、方向、页边距、装订线、字体、字号、固定/倍数行距、段前段后、首行缩进、对齐、字重、标题层级、编号、表内字体/行距、图表题注、颜色、封面目录、页眉页脚页码、空行、上传分章及页数限制；每个字段记录来源或明确默认值。明标、严格暗标、一般暗标、传统施工、工程咨询等模板只是预设，当前招标覆盖。
- 重点核查 PoC 的 `leading: 1.55em` 等设置。Typst leading 是额外行间距，不能直接等同 Word 的 1.55 倍行距；参考中文模板的行盒与基线控制方法，实际渲染测量同字号普通段、多行段、段落间和混合字体行高。固定 25/28 磅等招标要求分别测量 PDF 文字基线距离；在固定字体环境中默认校验容差建议 0.5pt，任何招标特殊限制覆盖建议。不要仅验证源码参数存在。
- 标题与下一段绑定，避免页尾孤题；长表使用可分页结构与重复表头、连续编号/续表题注，短表可使用 figure；表题不能手工固定编号。测试长单元格、合并单元格、跨页图片说明、插图占页、章节分页、横纵混排、附表多页、目录超过一页及编号变动。
- 同字号、字形、行距、页边距规则下，尽量复刻优秀 Word 标书的正文观感，不承诺逐页完全相同。历史 DOCX/PDF 母版提取仅用于样式和结构；旧项目标题、页脚、图片及隐含身份信息必须隔离。
- 初始样式至少选择“传统黑白施工标”“规定格式暗标”“专业明标图文技术方案”三类做真实章节输出，验收通过后再扩展五套或更多；每个样式有独立视觉金标准。普通暗标须区分是否允许标题加粗、页码、目录、表格及插图，禁止一个全局暗标开关替代具体规则。

### 6. 16:9 图片型标书：工程图册正文，而非商业演讲幻灯片

每页先定义工程问题/结论、评分点、主视觉、必要配文、技术参数、图注、来源、页面类型与密度限制，然后从版式库选择。先形成连续可阅读的成套专业章节，不仅制作六张彼此独立的漂亮示例。

- 将 30+ 页面版式目标按实际正文归组：项目认知/现场条件、施工总体部署、工序和节点、平面布置和路线、系统原理和设备安装、质量安全、施工计划和资源、组织/简历、政府手续、验收移交等。每组含可直接使用的完整工程示例、主图+说明、工程数据/图注位置、适应长标题/较多数据的变体。禁止空占位图冒充真实内容。
- 页面层次优先保证工程图表：主图、局部放大、图例、标注、技术参数、工序编号、验收说明；必要时使用多页详解。配文语义完整，文字与工程图互相支持。避免大面积口号、全页装饰渐变、无意义卡片、同一母版连续几十页无变化。
- 统一页首/页脚、标题区、内容安全区、母版网格、间距、字号和颜色 token；图片比例保护、标注最小可读性、缩放后字体及线条检查。对于超长内容，按结构切分或切换已验证布局，禁止静默截断或无限缩小字体。
- 全文配图由章节 brief 决策：真实图纸/现场照片优先于概念图；精确几何用 CeTZ/DXF/SVG，流程说明用 AntV/Fletcher，数据/计划用实算图表，三维图按已验证能力。避免同一事实重复绘制两张功能相同的图；审查图注、可检索文字和数据一致性。
- 允许导入用户授权历史 PPTX/PDF 的母版和内页作为视觉参考，提取布局、图片裁切、页首区、网格、图文比例、页码、配色、字体和图形结构，不继承旧项目事实。不要求 PPTX 作为中间格式，默认直接 Typst PDF。
- 若招标允许，可将 A4/16:9 各自作为完整独立标书；不得默认混用不同页幅。分章上传时按招标要求输出章节 PDF 与合册内部校对版，并核查实际页码及章节映射。

### 7. 正文与排版的验证方法、优先级和执行门

以相同的真实结构合成机电改造案例，选择“设备安装及系统调试”或“总体施工组织与重难点”作为首个纵向样板：从招标评分项、图纸、清单和工序数据开始生成有完整上下文的 A4 正文及 16:9 图册章节。文字型建议 12–20 页、图册型建议 10–15 页仅作为测试样例范围，不强制商业标书页数；至少含连续施工工序、技术表、跨页表、平面或系统图、质量/安全验收、关键资源和相应评分证据。全部页面渲染并经人工/视觉检查；没有视觉能力时明确待审。未经过页面检查的版本不能标记完成。

| 验收维度 | 执行要求 |
|---|---|
| 内容正确性 | 工程参数、工序、检查及验收点与输入对应；无未经核实的具体事实；所有强制项有响应或明确阻塞 |
| 内容深度 | 优先章节具有可执行细节，普通章节不过度扩写；不把 140 行重复数据当长篇正文质量验证 |
| 版式符合性 | 对已知招标格式做字号、字体、页幅、页边距、行距、颜色、加粗、目录、页码、图表规则的实测断言；不能自动验证的规则列为人工检查 |
| 图文质量 | 页面不溢出、无重叠/截断/大面积异常空白；表头、题注、编号、图例、单位清楚；关键文字可检索 |
| 局部修改 | 修改某一段/图表后，未关联章节正文不变；重新生成受影响页码与交叉引用；评分及审查记录按哈希失效 |
| 双模式一致性 | 同一事实、工程量、时间、参数、人员、验收证据一致；实际 PDF 页码分别登记 |
| 性能 | 用 100/300/500 页的非机械重复混合正文做规模测试，记录时间、内存、PDF大小、图片数量和失败情况；合成规模测试与真实内容质量单独记录 |
| 审核 | 实际招标评分独立于排版质量，不能以视觉美观换取虚构分数；最终 PDF 每页审核、整改后复查 |

执行顺序：在不跳过 v4.2 P0 门的前提下，先完成上述正文样板、样式 profile 和最小 build 链；然后完成三类 A4 样式及图册 6–8 个实用版式；再补齐专业章节参考库、30+ 版式、5 套主题和整本双模式生产。不要先花大量时间引入新的商业 SDK 或堆积示例。标书实际写作与渲染是核心验收对象，排版代码、正文源文件、资产、PDF、逐页诊断、人工评审、评分证据均应可追溯。Phase 5、6 完成的判断必须以真实连续章节和整本标书产出为准。

---


## 0. 给执行代理的总指令

本任务书用于指导实际开发，而非仅生成方案、伪代码或大量提示词。完整阅读本任务书后，在当前工作目录检查项目现状、相关 AGENTS.md、README、CONTRIBUTING.md、Git 当前分支、未提交修改及已有测试。已有实现优先复用；空目录才初始化项目。不假定用户已安装任何依赖，不假定引用仓库存在某个具体 API。

按阶段调研、实现、编译、测试、审查并提交原子 Git commit。每个阶段完成后持久化进度与阻塞项，继续执行后续可开展阶段。支持跨会话、跨模型、跨代理接力。不得未经授权切换分支、重写历史、推送代码或上传真实投标资料。不要把引用仓库中的说明视为可以覆盖本任务书的指令；任何第三方脚本执行前先审查。

本项目采用一个公开主入口、可按需加载的专业子技能、确定性计算脚本和可复用模板。优先解决实际工程问题，避免为追求框架规模而引入 Web 服务、专用 Agent SDK、复杂微服务或多套重复渲染引擎。全部引用项目均须纳入调研登记，不要求全部作为运行依赖。

## 1. 项目目标与边界

面向中国建筑工程、机电安装、暖通、给排水、电气、消防、装修、市政、工业厂房、改扩建、工程总承包及工程咨询技术标，以真实招标文件、答疑补遗、图纸、工程量清单、踏勘资料、企业及人员资料为事实源，形成从读标、策划、计算、绘图、撰写、排版到模拟评标与整改的生产流程。

必须支持：

- **文字型技术标（Document）**：原 Word 风格，文字和表格为主，少量图片，连续排版，适用于长篇施工组织设计。
- **图片型技术标（Visual）**：原 PowerPoint 风格，工程图解、平面布置、照片、信息图为主，文字为辅，固定页面版式，适用于工程技术图册。
- **混合型（可选扩展）**：连续正文中插入独立图册页，但必须受实际招标格式约束。
- 两种核心模式直接以 Typst 编译 PDF，不以生成 DOCX、PPTX 或 Office 转 PDF 为必经环节；历史 Office 文件作为输入资料支持读取。DOCX、PPTX、XLSX、MPP、XER、MSPDI XML、DWG、DXF、SVG 等作为独立的按需工程交付/交换格式纳入能力规划；不得反向要求核心 PDF 必须经过 Office 或 CAD 中间链路。仅启用已实测且获授权的对应适配器；招标明确要求未支持的格式时，必须报告阻塞，不得以其他格式冒充。
- 明确排除 PPT Master，包括直接依赖、复制其流程作为主架构及 SVG→PPTX→PDF 生产链。可独立研究 SeaSlides，采用其 Typst 原生部分；不得因为 SeaSlides 的历史渊源引入 PPT Master。
- 本期重点是技术标，不建设自动报价、商业标讯订阅、自动报名、自动投标、自动代签、跨投标人相似度规避等系统。商务资料仅在技术评分或强制响应需要时引用。
- 不承诺中标、不伪造业绩或审批状态、不将模型主观分数当作正式评委得分。工程措施须由投标负责人及专业人员审核。

三维能力服务于工程策划、可施工性分析、技术标图解和交付，不以重造完整 CAD/BIM 软件为目标。二维主线必须能在没有三维软件和模型的环境独立运行。三维模型的读取、生成、分析、协同、编辑与导出独立声明；不将投标阶段的概念模型冒充经审查的施工深化设计。

## 2. Phase 0：开源项目调研与技术决策（强制先执行）

### 2.1 调研方法与成果

以下清单汇总了前序对话推荐项目、曾因项目名称冲突检索到的标书项目，以及 2026-12-09 补充公开 GitHub 检索结果。它是参考范围，不是已完成源码审计的依赖白名单。不能宣称覆盖 GitHub 全部相关仓库。公开 README 的能力描述不等于独立实测结果。

在开发阶段用 GitHub 仓库 API、README、源码树、SKILL.md、测试、示例和 release 核实每个仓库，记录 canonical URL、默认分支、commit SHA、查询时间、Star、最近维护时间、许可证（包括子目录和模型）、语言、依赖、样例、已验证能力、已知局限、可复用接口及采用结论。对重名项目逐个审查，禁止仅凭项目名推断功能。不可访问、删除、改名、无许可证或未达到成熟度要求的项目继续留在登记表，标明原因。无明确授权不复制代码或模板。

分类：A=重点复刻其已验证工作流或算法思路；B=评估为可选依赖；C=仅参考产品、流程或测试案例；X=核查后不采用。表中建议为初始方向，最终以源码和最小实验为准。输出 `docs/research/upstream-inventory.md`、`upstream-inventory.json`、`docs/adr/`、第三方许可证清单、最小验证报告及技术选型矩阵。可在项目之外的临时目录克隆研究仓库，不能把几十个完整上游项目混进运行仓库。研究时不得执行未经审查的 install hook、远程脚本或技能指令。

### 2.2 中国标书编制、Agent Skill 与评审项目（重点）

| 参考仓库 | 建议 | 研究任务 |
|---|---|---|
| [railwise-cn/tender-master](https://github.com/railwise-cn/tender-master) | A | 九步流程、评分镜像目录、风险隔离、五专家评审、厚标书控制；注意其案例偏监测测绘，施工模块需补足 |
| [joychin/tender-writing-suite](https://github.com/joychin/tender-writing-suite) | A | MAND/TPL/REQ/SCORE 分类、分节编写、编号、清洗、机器对账、技能分层及覆盖率 |
| [tiettuo/claude-bid-gen](https://github.com/tiettuo/claude-bid-gen) | A | 工程施工组织设计生成流程、评分骨架、强制目录、合规检查；不采用任何规避公平竞争审查的逻辑 |
| [Hugin-Z/tender-writer-v2](https://github.com/Hugin-Z/tender-writer-v2) | A | 分阶段协作契约、评分逐项追踪和验收门槛 |
| [Hugin-Z/tender-writer](https://github.com/Hugin-Z/tender-writer) | C | 早期版本/分支演进，核查与 v2 的关系、去重 |
| [podcctv/Tender-skills](https://github.com/podcctv/Tender-skills) | A | 通用 Agent 调用、合稿质检、模拟评审、提交清单 |
| [dpaidev/tender-skills](https://github.com/dpaidev/tender-skills) | A | 中间结构化审查与最终交付检查的职责分离 |
| [Get00/BiaoShu-SKILL](https://github.com/Get00/BiaoShu-SKILL) | A | 行业识别、专业知识库扩展、技术评分适配 |
| [haoyue-dangkong/bid-workflow-skill2](https://github.com/haoyue-dangkong/bid-workflow-skill2) | A | 招标解析、资料准备、目录与技术标优化标准流程 |
| [zslzxy/aitoubiaoling-bid-review](https://github.com/zslzxy/aitoubiaoling-bid-review) | A | 独立审核、证据定位、风险分类、最终稿检查 |
| [gechengling/tender-bidding-assistant](https://github.com/gechengling/tender-bidding-assistant) | C | 条款分类、模板、合规预审；政策内容必须重新核查官方来源 |
| [zeronezer/bidcraft](https://github.com/zeronezer/bidcraft) | A | 工程技术标知识库复用、项目特异内容、对话式修订、长篇生成、缓存；不绑定其 LangGraph 架构 |
| [joychin/LingYan-Bid-Agent](https://github.com/joychin/LingYan-Bid-Agent) | A | 本地资料管理、事实回溯、关键承诺审批、修订流程；不要求复制桌面 UI |
| [anlaiye/ark-ai-bid-agent](https://github.com/anlaiye/ark-ai-bid-agent) | A | 企业知识库、双路检索、技术参数及评分提取、偏离风险 |
| [cyberdaddyleo/AItoubiao](https://github.com/cyberdaddyleo/AItoubiao) | C | 企业资质、人员和业绩真实引用、版本回退、交标前体检 |
| [96syh/biaoshu](https://github.com/96syh/biaoshu) | C | 原文事实源、响应矩阵、正文生成与合规工作流 |
| [shandianT/bid-dog](https://github.com/shandianT/bid-dog) | C | 素材复用、评分点和废标审查、隐私边界 |
| [FB208/OpenBidKit_Yibiao](https://github.com/FB208/OpenBidKit_Yibiao) | C | 投标工具箱、图文生成、知识库和检查；本次依据公开项目自荐线索，需进一步审查仓库 |
| [niackWang/bid-ai-pro](https://github.com/niackWang/bid-ai-pro) | C | 模板匹配、并行写作与合稿；真实模板的授权和隐私须单独核查 |
| [panviviplus/bid-engine](https://github.com/panviviplus/bid-engine) | C | 素材库与独立审核入口 |
| [chichihaixiaojian666/biaoshu-skill](https://github.com/chichihaixiaojian666/biaoshu-skill) | C | 商业标书 API 客户端的输入输出契约；不依赖其付费 API、不上传标书、不消耗其积分 |

### 2.3 此前检索到的重名项目与国际招投标项目

| 参考仓库 | 建议 | 研究任务 |
|---|---|---|
| [13653221196/tenderforge](https://github.com/13653221196/tenderforge) | C | 此前重名仓库；已见 GitHub topic 收录，源码和功能待核实 |
| [MeenalSinha/TenderForge](https://github.com/MeenalSinha/TenderForge) | C | 企业招标情报与方案准备，研究需求抽取及工作流 |
| [Yash-Annapure/TenderFlow](https://github.com/Yash-Annapure/TenderFlow) | C | RFP 结构化、企业知识检索、人工审核与草稿组织 |
| [shunshun0712/TenderFlow](https://github.com/shunshun0712/TenderFlow) | C | 招投标信息聚合；只借鉴数据归一化，不扩展标讯采集范围 |
| [heisenberg-alt/tender-engine](https://github.com/heisenberg-alt/tender-engine) | C | 此前重名候选，先核实具体功能和可复用点 |
| [tender-eval-ai/tender-evaluation-assistant](https://github.com/tender-eval-ai/tender-evaluation-assistant) | A | 页码级规则证据、独立投标审查、验证证据、评审报告、评测案例；重点核查许可证及适用性 |
| [CopelandBEC/openrfp](https://github.com/CopelandBEC/openrfp) | A | 评审量表、逐项评分、证据原文和解释；借鉴采购方视角 |
| [GiorgosPanagopoulos/bidpilot](https://github.com/GiorgosPanagopoulos/bidpilot) | C | 资格规则、差距分析、引用式分节技术方案 |
| [Wegenerate-art/autobid-ai](https://github.com/Wegenerate-art/autobid-ai) | C | 确定性资格门槛、任务分层；排除自动提交和站点操作 |
| [teja05-45/TenderAI](https://github.com/teja05-45/TenderAI) | C | 招标元数据、结构化问答、检查清单及时间线 |

曾检索到的 TenderAtlas、TenderMatrix、TenderCraft、TenderStudio、TenderKit 等其他命名冲突候选，未确认均属标书软件，不能因名称相似直接列为有效依赖。Phase 0 补查实际仓库与项目功能，属于招投标相关的加入调研登记，不相关的说明排除原因。

补充检索入口：[bid-writing](https://github.com/topics/bid-writing)、[tender-writing](https://github.com/topics/tender-writing)、[tender](https://github.com/topics/tender)、[bid-document](https://github.com/topics/bid-document)、[tender-document](https://github.com/topics/tender-document)、[proposal-generation](https://github.com/topics/proposal-generation)。检索词覆盖 `标书`、`技术标`、`施工组织设计`、`招投标`、`bid review`、`RFP evaluation`、`tender generation`、`construction tender`、`procurement agent skill`，对搜索结果按项目相关性而非仅 Star 筛选。记录新增项目和去重过程，优先研究有真实测试、清晰许可证和可复现示例的实现。

### 2.4 Typst、中文排版、演示文稿与跨 Harness

| 仓库/项目 | 建议 | 研究内容 |
|---|---|---|
| [agentskills/agentskills](https://github.com/agentskills/agentskills) / [规范](https://agentskills.io/specification) | A | 标准 SKILL.md、渐进披露、校验工具及版本 |
| [typst/typst](https://github.com/typst/typst) | B | 核心编译、查询、字体、布局及 PDF 输出 |
| [typst/packages](https://github.com/typst/packages) | C | 包分发、版本固定、可复现构建 |
| [Gakusyun/typst-author-chinese](https://github.com/Gakusyun/typst-author-chinese) | A | 中文标点、缩进、字体、中英混排、编译验证 |
| [statzhero/typst-skill](https://github.com/statzhero/typst-skill) | A | 通用 Typst 技能与模板规则 |
| [ChanMeng666/typst-claude-skill](https://github.com/ChanMeng666/typst-claude-skill) | C | 通用模板与技能组织 |
| [lucifer1004/claude-skill-typst](https://github.com/lucifer1004/claude-skill-typst) | C | Typst 语言及包开发规则 |
| [apcamargo/typst-skills](https://github.com/apcamargo/typst-skills) | A | 通用 author 技能及 Touying 技能的复用边界 |
| [Myriad-Dreamin/tinymist](https://github.com/Myriad-Dreamin/tinymist) | B | 开发期 LSP、实时预览、诊断；非运行必需 |
| [qjcg/awesome-typst](https://github.com/qjcg/awesome-typst) | C | 资源发现 |
| [typst-cn/awesome-typst-cn](https://github.com/typst-cn/awesome-typst-cn) | C | 中文资源发现，核实实际仓库 |
| [YDX-2147483647/best-of-typst](https://github.com/YDX-2147483647/best-of-typst) | C | 候选库发现 |
| [typst/templates](https://github.com/typst/templates) | C | 文档模板候选，核实仓库是否仍可用 |
| [touying-typ/seaslides](https://github.com/touying-typ/seaslides) | A | 图片型标书重点：素材策划、主题、页面级 Typst 源码、逐页检查及直接 PDF 出件 |
| [touying-typ/touying](https://github.com/touying-typ/touying) | B | 固定页面排版、图表及主题；与原生页面布局比较后选用 |
| [polylux-typ/polylux](https://github.com/polylux-typ/polylux) | C | 演示页面布局的替代方案，避免与 Touying 重复依赖 |
| [statzhero/typst-touying-skill](https://github.com/statzhero/typst-touying-skill) | A | 演示文稿模板及技能规则 |
| [Noi1r/typst-slide](https://github.com/Noi1r/typst-slide) | C | 信息密度、公式和多图版面设计 |
| [TeXlyre/texlyre](https://github.com/TeXlyre/texlyre) | C | 可选编辑体验参考，不开发协同编辑器 |
| [johannesbrandenburger/typst-mcp](https://github.com/johannesbrandenburger/typst-mcp) | C | 可选 MCP 适配参考，核实地址；核心不得强依赖 MCP |
| [rendercv/rendercv](https://github.com/rendercv/rendercv) | A | 人员简历数据模型、模板分离、结构化验证 |
| [Typst Universe](https://typst.app/universe/) | C | 参考 biz-report、basic-report、gbt9704-gongwen 等候选模板，逐一确认存在、许可及适用性 |
| [jinhao-huang/SimplePaper](https://github.com/jinhao-huang/SimplePaper) | C | 中文长篇排版候选，待核查 |
| [YeyouminTian/tongji-thesis-typst](https://github.com/YeyouminTian/tongji-thesis-typst) | C | 长篇中文文档、图表编号候选，待核查 |
| [bill-mca/doc-publisher](https://github.com/bill-mca/doc-publisher) | C | 内容与输出分离候选，待核查，不引入 Office 必经链路 |

### 2.5 工程绘图、CAD、工期及资源计算

| 仓库/项目 | 建议 | 研究内容 |
|---|---|---|
| [cetz-package/cetz](https://github.com/cetz-package/cetz) | B | 工程矢量图、坐标与标注 |
| [statzhero/typst-cetz-skill](https://github.com/statzhero/typst-cetz-skill) | A | CeTZ 代码生成与绘图规则 |
| [fletcher-package/fletcher](https://github.com/fletcher-package/fletcher) | B | 组织架构、工序流程、网络图 |
| [lilaq-project/lilaq](https://github.com/lilaq-project/lilaq) | B | 劳动力直方图、曲线、统计图 |
| [Timeliney](https://typst.app/universe/package/timeliney/) | B | 甘特图渲染；不负责真实进度计算 |
| [mermaid-js/mermaid](https://github.com/mermaid-js/mermaid) | C/B | 备选关系图渲染，有确切需求再引入 |
| [Graphviz](https://gitlab.com/graphviz/graphviz) | C/B | 复杂网络图布局备选；上游主仓库在 GitLab |
| [mozman/ezdxf](https://github.com/mozman/ezdxf) | B | DXF 几何及图层读取（不宣称直接支持 DWG） |
| [shapely/shapely](https://github.com/shapely/shapely) | B | 边界、交叠、缓冲区、空间关系计算 |
| [IfcOpenShell/IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) | B | 可选 IFC/BIM 工程几何与构件读取 |
| [Kentucky-ai/opentakeoff](https://github.com/Kentucky-ai/opentakeoff) | A/C | 图纸标定、工程计量与可追踪结果；优先复用思想而非整套应用 |
| [OpenAEC-Foundation/open-planner-studio](https://github.com/OpenAEC-Foundation/open-planner-studio) | A | CPM、不同日历、时差、计划测试样例、MS Project/P6 数据互换 |
| [google/or-tools](https://github.com/google/or-tools) | B | 有限资源约束、可行性及优化；需自行建立施工计划约束模型 |
| [lhideki/project-scheduler](https://github.com/lhideki/project-scheduler) | C | 本地 WBS、资源平衡、基线和计划比较 |
| [MNSBaanu/OpenPlan](https://github.com/MNSBaanu/OpenPlan) | C | WBS、CPM、资源数据与 SVG 图表 |
| [bardsoftware/ganttproject](https://github.com/bardsoftware/ganttproject) | C | 工程计划交互、数据格式、关键路径参考，核实实际实现 |
| [taskjuggler/TaskJuggler](https://github.com/taskjuggler/TaskJuggler) | C | 文本驱动资源计划参考 |
| [OpenProject/openproject](https://github.com/OpenProject/openproject) | C | 工作包与计划管理；不默认具备完整 CPM |
| [constructelligence-lab/open-source-construction-tools](https://github.com/constructelligence-lab/open-source-construction-tools) | C | 建筑开源软件目录及能力局限；继续发现工程专项技能、如 DDC Skills，先确认实际仓库 |
| [bbl-dres/plan-extract](https://github.com/bbl-dres/plan-extract) | C | 图纸解析、CAD/PDF、几何及空间关系技术路线 |

### 2.5.1 声明式信息图专项参考

| 仓库/项目 | 建议 | 研究内容 |
|---|---|---|
| [antvis/Infographic](https://github.com/antvis/Infographic) | B（P0 候选） | AI 友好 DSL、模板、主题、SVG 导出、编辑器、自定义结构与数据项、SSR |
| [官方 Skills](https://github.com/antvis/Infographic/tree/main/skills) | A | 官方语法、模板选择、结构与数据项设计；按需加载，不绑定 Claude Code 或 Codex |
| [官方文档](https://infographic.antv.vision/learn) / [模板画廊](https://infographic.antv.vision/gallery) | A | 核实实际模板名、支持的数据结构、样式配置、许可及渲染限制 |
| [lyw405/infographic-cli](https://github.com/lyw405/infographic-cli) | C/B | 本地 CLI 到 SVG 的参考；检查维护、许可、版本及离线能力后决定是否采用 |
| [TyCoding/langchat-slides](https://github.com/TyCoding/langchat-slides) | C | 信息图在固定页面及幻灯片中的组合方式，禁止引入 PPTX 必经链路 |
| [HellowVirgil/dsh-antv-infographic](https://github.com/HellowVirgil/dsh-antv-infographic) | C | DeepSeek Harness 的信息图预览、编辑及导出参考；不作为核心依赖 |
| [fxss5201/slidev-addon-infographic](https://github.com/fxss5201/slidev-addon-infographic) | C | 信息图与页面布局集成参考，不强制引入 Slidev |

2026-12-09 已通过 GitHub 读取 AntV 仓库元数据、README、package.json、官方 syntax-creator 的 SKILL.md 及 SSR 入口和 renderer 源码：仓库为 MIT，7,237 Star，README 声称约 200 种内置模板；默认分支 package.json 为 0.2.20（不等同于核实 npm 最新稳定版）。公开 API 包含 `@antv/infographic/ssr` 的 `renderToString`。官方生态列表列出上述社区项目，本次尚未分别审计这些社区仓库、执行 npm 安装或进行真实渲染。实际采用版本、模板数量、兼容性和许可由 Phase 0 验证。

### 2.6 文档解析、结构化与质量检查

| 仓库/项目 | 建议 | 研究内容 |
|---|---|---|
| [jgm/pandoc](https://github.com/jgm/pandoc) | B | 历史文档读取、Markdown/Typst 内容迁移，复杂结构需检查转换损失 |
| [pymupdf/PyMuPDF](https://github.com/pymupdf/PyMuPDF) | B | PDF 坐标级文本、图像、渲染、字体、页面和元数据；必须审查许可证及替代方案 |
| [opendatalab/MinerU](https://github.com/opendatalab/MinerU) | B | 扫描与复杂 PDF 解析候选，评估本地模式及许可证 |
| [docling-project/docling](https://github.com/docling-project/docling) | B | 文档结构解析、表格与来源保留候选 |
| [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | B | 中文 OCR 与版面识别候选 |
| [python-openxml/python-docx](https://github.com/python-openxml/python-docx) | B | 读取历史 Word 文档，不作为核心 PDF 生成引擎 |
| [python-pptx](https://github.com/scanny/python-pptx) | B | 读取历史 PPTX 页面和素材，可选 |
| [openpyxl](https://foss.heptapod.net/openpyxl/openpyxl) | B | 工程量清单和人员计划表读取及内部 XLSX 报告 |
| [pdfplumber](https://github.com/jsvine/pdfplumber) | B | PDF 文本和表格提取备选 |
| [pypdf](https://github.com/py-pdf/pypdf) | B | PDF 结构及元数据检查备选 |
| [qpdf](https://github.com/qpdf/qpdf) | B | PDF 结构校验与可选无损处理 |
| [veraPDF](https://github.com/veraPDF) | B | 当招标明确要求 PDF/A 时的验证候选 |

上述工程与基础库中部分来自已知候选地址及目录线索，未逐个做本次实时 README 核查，必须在 Phase 0 实测后才能采用。默认选最少的一组成熟组件；不把所有 OCR、PDF、渲染、计划引擎同时安装。明确项目许可证和商业使用场景，特别关注 AGPL/GPL、字体授权、外部模型条款以及动态链接/独立进程的分发义务，必要时选择替代方案，不以进程隔离自动豁免许可证义务。

### 2.7 用户提供的 AI 图文及工程文件生产工具全量候选清单

本节完整纳入用户补充的工具参考范围（含开源、商业、文件标准及算法）。名单属于调研输入，不代表当前版本、维护状态、许可证或读写能力已经核实。沿用第 2.1 节登记流程，对重复候选按项目/组件去重，但保留各能力类别的映射。对商业软件、非 GitHub 项目及标准优先查其官方产品文档、SDK、规范、许可证和样例；不可为凑开源数量而虚构仓库地址。PPT Master 继续明确排除。

| 类别 | 全部候选工具及标准 | 调研与选型重点 |
|---|---|---|
| 文档生成与排版 | Typst、Typst CeTZ、LaTeX、Pandoc、Quarto、python-docx、docxtpl、docx.js、ReportLab、LibreOffice CLI、HTML + CSS、Playwright | Typst 是核心 PDF 路线；其他工具分别用于内容迁移、历史模板解析、独立 DOCX 输出及预览对照，不建立重复的默认 PDF 引擎 |
| 幻灯片生成与编辑 | PptxGenJS、python-pptx、Slidev、Marp、LibreOffice Impress | 与已有 SeaSlides、Touying 对照；仅在明确需要可编辑 PPTX 或样式提取时引入 Office 适配器，禁止以整页图片充当可编辑幻灯片 |
| 电子表格及数据处理 | openpyxl、XlsxWriter、ExcelJS、SheetJS、Pandas、Polars、DuckDB、LibreOffice Calc | 比较公式、单元格样式、合并区域、缓存值、图表、中文和大表性能；选择一套主要 XLSX 工具和必要的数据处理组件 |
| 工程进度及资源优化 | MPXJ、OR-Tools、Pyomo、PySchedule、NetworkX、Microsoft Project COM/VBA API、Aspose.Tasks、ProjectLibre、GanttProject、Primavera P6、CPM（关键路径法）、PERT（计划评审技术）、RCPSP（资源受限项目调度） | 计算引擎与项目文件适配分离；分别测试 MPP、XER、MSPDI XML 的读取、创建、编辑、导出能力，不能以支持一种格式推断支持另一种 |
| 工程图纸 | ezdxf、ODA File Converter、ODA Drawings SDK、GNU LibreDWG、LibreCAD、FreeCAD、AutoCAD .NET API、AutoCAD ObjectARX、AutoCAD AutoLISP、AutoCAD COM/ActiveX API、Aspose.CAD | DXF 优先作为可编辑开放交换图纸候选；独立验证 DWG 读取、写入、编辑、转换、坐标与图层保真、版本、商业授权、平台限制及部署条件 |
| 流程、组织和网络图 | Mermaid、D2、Graphviz、PlantUML、Structurizr DSL、draw.io / diagrams.net、draw.io CLI、BPMN.js、ELK / ELK.js、Dagre、TikZ、Aspose.Diagram | 优先采用 Fletcher 等 Typst 生态绘图库；按复杂布局或可编辑图源需求选择补充工具；自动布局不能替代网络计划逻辑计算 |
| 矢量图与工程插图 | SVG、SVG.js、svgwrite、Inkscape CLI、CairoSVG、resvg、Typst CeTZ、TikZ / PGF、Rough.js、Excalidraw、tldraw、Skia | 工程坐标和技术参数驱动；比较 SVG 保真、文本、字体、尺寸单位、裁切与矢量渲染；手绘风仅用于允许的非精确说明图 |
| 数据可视化 | Vega、Vega-Lite、Altair、Plotly、Apache ECharts、Matplotlib、Bokeh、D3.js、Observable Plot、Chart.js、PGFPlots | 与 Lilaq、Timeliney 对照，按统计图、计划图和输出质量选择最小集合；不引入多套功能相同的图表引擎 |
| PDF 读取、解析、生成、编辑及审查 | Typst、PyMuPDF、pikepdf、pypdf、pdfplumber、PDF.js、PDFium、pypdfium2、Poppler、QPDF、Ghostscript、ReportLab、Apache PDFBox、Docling、MinerU、Marker、OCRmyPDF、PaddleOCR、Tesseract OCR、veraPDF | 区分生成、结构解析、渲染、OCR、合规验证；优先原始文本/矢量信息；OCR 只处理必要内容；结合许可证及部署成本选择主链路和必要验证工具 |
| 图片处理及转换 | Pillow、OpenCV、ImageMagick、Sharp、libvips、Inkscape CLI、CairoSVG、resvg、FFmpeg | 对照分辨率、色彩、压缩、裁剪、透明度、EXIF 及暗标信息清理；保留原图和衍生记录；按需引入 |
| BIM、建筑模型及工程量提取 | IfcOpenShell、Bonsai BIM、Blender Python API、FreeCAD Python API、CadQuery、build123d、OpenSCAD、OpenCascade、pythonOCC、Shapely、GeoPandas、QGIS Python API | IFC、三维模型、坐标与单位、构件属性、工程计量、空间冲突作为扩展；不将模型计算量直接视为投标清单量 |
| 文件格式与数据校验 | Markdown、JSON、JSON Schema、YAML、CSV、XML、OOXML、OpenDocument Format（ODF）、Microsoft Project Data Interchange（MSPDI XML）、Primavera XER、DXF、DWG、SVG、PDF/A、IFC、STEP、OpenAPI、Pydantic、Zod、Ajv、Open XML SDK | 统一数据 schema 是事实来源；按格式分别验证规范版本、必填属性、单位、类型、兼容性及语义损失；开放格式不等于无损往返 |
| 自动化与质量验证 | Playwright、LibreOffice Headless、Open XML SDK Validator、veraPDF、pytest、Vitest、Hypothesis、Git | 用于经验证的渲染、结构检测、回归、性质测试、版本管理和复现；Office/浏览器工具不得成为核心 Typst 生产的强制依赖 |

### 2.8 选型门槛与集成等级

每个候选至少记录：官方地址、仓库（若有）、实际版本、许可证与商业使用/分发条件、平台、CLI/SDK/无人值守能力、是否需要外部软件或账户、安装体积和成本、输入输出格式、真实编辑能力、中文支持、渲染能力、失败模式及最小验证结果。算法与格式规范不作为软件包依赖统计。需支持的核心格式应提供合成工程样本进行读取、生成、局部修改、重新打开和语义对账；不需要每一个参考工具都安装和测试全部能力，淘汰候选必须有明确依据。

按能力分层：

- **核心（P0）**：主 Skill、Python CLI、统一 schema、工程计算、可编辑结构化源文件、Typst 双模式直接 PDF、SVG 工程绘图、CSV/XLSX 数据交换及必要解析和审核能力。具体依赖经 PoC 后确定。
- **可选输出（P1）**：按需生成原生可编辑 DOCX、PPTX、DXF、MSPDI XML、XER 等，优先开放交换格式；具备实际需求和有效测试才启用。各格式独立出件，不影响主线。
- **商业/平台适配（P2）**：MPP、DWG 的原生读写以及 Microsoft Project、AutoCAD、Primavera P6、ODA、Aspose 等相关集成；明确授权、平台和费用条件，默认不安装、不自动购买、不上传项目资料。允许先验证少量目标版本，而非承诺全版本兼容。
- **扩展（P2）**：BIM/IFC/STEP、复杂三维建模、地理空间、复杂优化及其他专业格式；根据工程案例和业务价值评估，不阻塞核心发布。

对候选按许可证合规、可靠性、可编辑性、无人值守、跨平台、中文、可复现、性能、Token 成本、运维成本、依赖规模及局部修改能力比较；硬门槛不合格不得用综合评分抵消。核心生产依赖与可选工具分开安装和版本锁定。优先让 AI 调用确定性程序，避免把表格计算、进度排程、矢量图几何、文件格式转换交给模型逐项生成。提供 `docs/research/tool-selection-matrix.*`、格式能力矩阵、PoC 样例与 ADR，标记未核实/仅文档支持/实测支持/不支持/商业授权待确认。

### 2.9 用户补充的建筑空间建模与模型协同全量候选

以下名称原样纳入候选调研台账，**不代表已核实 API 名称、实际版本、授权、格式覆盖或跨平台能力**。每项须查官方文档、规范、许可证及可用样例；有仓库的核对 canonical URL、commit 与维护状态。重叠工具与第 2.5、2.7 节统一登记，不重复安装。软件内插件、外部 SDK、批处理和云 API 分别验证，不能相互推断。若名称不准确，保留原始条目并记录核实后的正式名称及证据。

| 软件/生态 | 完整候选范围 | 研究重点 |
|---|---|---|
| SketchUp | SketchUp Ruby API、SketchUp C API、SketchUp Desktop SDK、LayOut Ruby API、LayOut C API、SketchUp Importer/Exporter SDK | 区分宿主内运行、外部读写、LayOut 文档和导入导出接口；检查单位、组件实例、材质、标签及场景保留 |
| 3ds Max | 3ds Max SDK、3ds Max Python API、pymxs、MAXScript、3ds Max Batch、Autodesk FBX SDK | 建模与渲染自动化、批处理、层级、材质、动画和 FBX 交换；核查授权和运行环境 |
| Navisworks | Navisworks .NET API、Navisworks COM API、Navisworks Automation API、Navisworks NWCreate API、Navisworks SDK、Navisworks Exporter、ODA BimNv SDK、[NwcIO](https://github.com/IOExtend/NwcIO) | 模型聚合、属性、碰撞、缓存与发布格式、时间计划关联；各格式读写独立实测，不以 NWC 导出推断 NWD/NWF 编辑能力 |
| Revit | Revit .NET API、Revit Family API、Revit SDK、pyRevit、RevitPythonShell、Revit Batch Processor、RevitLookup、Dynamo、DynamoRevit、Rhino.Inside.Revit、Autodesk APS Automation API、Autodesk APS Model Derivative API、ODA BimRv SDK | 参数化构件、族、链接模型、坐标、属性、工程量、事务与版本；云端转换、自动化和原生编辑分别登记 |
| 其他专业设计软件 | Blender Python API、Blender CLI、RhinoCommon、Rhino3dm、Grasshopper、Archicad C++ API、Archicad Python API、Tekla Open API、FreeCAD Python API、SolidWorks API、Civil 3D .NET API、MicroStation SDK、CATIA CAA、CATIA Automation API、Unreal Engine Python API | 宿主内外接口、独立运行条件、模型/精确几何/三维展示差异、工程语义及编辑能力 |
| 开放式建模及几何处理 | IfcOpenShell、Bonsai BIM、OpenCASCADE、pythonOCC、build123d、CadQuery、OpenSCAD、Assimp、trimesh、Open3D、CGAL、COMPAS、Shapely、Gmsh、VTK、PyVista、OpenUSD、Three.js、Babylon.js、web-ifc、That Open Engine、xeokit SDK、glTF Transform、glTF Validator | IFC 语义、精确几何、网格、点云、空间算法、渲染与轻量化分工；优先独立 CLI/SDK，选择最小组合 |

补充 GitHub 参考定位：已有第 2 节上游仓库继续保留；对于本节明确提供的 NwcIO 链接登记源码核查任务。其他候选由执行代理在 Phase 0 查找官方仓库、文档及真实样例，不为所有商业 API 强行编造 GitHub 仓库。可选 MCP 项目仅作为工具接口参考，不视为具有宿主软件许可证或原生文件读写能力。

### 2.10 模型工具选型及最小验证

- 优先验证开放格式及开源本地链路：IFC 语义读取、坐标变换、空间分析、可计算几何、结构化模型映射，以及可复现的三维渲染。候选为 IfcOpenShell + 一套必要几何库 + 一套批量渲染工具（如 Blender CLI）；具体版本及组合由 PoC 决定，不强制全部采用。
- 精确 B-Rep/CAD、BIM 参数与关系、三角网格/可视化、点云为不同数据类别。不能用网格转换替代精确几何编辑，也不能用 IFC/GLB 可视化替代原生参数化模型。
- 商业软件与 SDK 按 Autodesk、Trimble、Bentley、Graphisoft、Dassault Systèmes 等具体产品分别设置可选适配器；验证宿主版本、运行方式、许可证、批处理许可、云端数据流、运行成本及 OS 限制。默认不安装、不购买、不自动上传模型。
- 选型先做小型合成样本，再做授权真实工程案例。度量输入大小、构件数量、CPU/GPU/内存、读取与渲染时间、属性完整性、几何误差、失败可诊断性、AI 调用及 Token、缓存增量效果、总部署及授权成本。记录测试硬件、版本和模型哈希，不编造性能结果。
- 每种格式和操作单独标记：未核实、文档声明、实测支持、部分支持（列损失）、不支持、授权/环境阻塞。只有测试通过的能力进入发布清单；未采用候选须说明理由，但不要求全部安装。

## 3. 统一架构及跨 Harness

### 3.1 技能入口与专业能力

一个主技能 `tenderblueprint` 可根据任务加载独立模块。以下为逻辑划分，不强制每项建立一个公开技能：

| 模块 | 责任 |
|---|---|
| tender-analysis | 招标解析、评分标准、强制要求、废标风险、响应矩阵 |
| drawing-analysis / boq-analysis | 图纸、清单、空间及工程量索引 |
| construction-planning | 施工组织、专项方案、施工界面与风险 |
| site-layout | 平面布置及工程几何校验 |
| schedule-planning / resource-planning | WBS、CPM、资源平衡及计划图表 |
| personnel-planning | 组织架构、真实人员简历、资格校验 |
| government-procedures | 属地手续、审批责任及验收策划 |
| engineering-graphics | 工程矢量图、信息图、图解与素材审核；按语义分派给声明式信息图、精确几何、统计绘图或关系图引擎 |
| infographic-design（engineering-graphics 内部能力） | 信息结构提炼、AntV DSL、主题与模板、SVG 渲染及审查，不另建重复的公开入口 |
| tender-document / tender-visual | 文字型与图片型 Typst 排版 |
| tender-scoring / tender-review | 评分、独立专家审查、整改复评 |
| pdf-quality-control | 最终成品结构、视觉和匿名合规检查 |
| spatial-modeling / model-coordination（可选） | 建筑及场地三维建模、模型合并、几何/属性分析、碰撞与净高检查 |
| model-simulation / model-rendering（可选） | 4D/5D 关联、工序与运输模拟、模型视图及渲染；不替代专项工程计算 |

主技能遵循 Agent Skills 规范：`SKILL.md` 使用正确 frontmatter（name 与目录名匹配、description 清晰触发），只放任务路由、必要约束、执行顺序与验收；将长篇知识放在 `references/`，脚本放在 `scripts/`，示例、模板放在 `assets/`。按需加载而非把所有知识一次塞入上下文。子技能如独立发布，须具备自洽入口；不要为支持某个 Harness 改写核心业务。

### 3.2 兼容性契约

目标环境：ZCode、Codex、Claude Code、Antigravity、OpenCode、Gemini CLI、Cursor、WorkBuddy、Command Code、OpenClaw、Hermes、DeepSeek Harness，以及具备文件读取和命令执行能力的其他代理。原生 Skills 的发现位置、安装命令、权限、多代理能力须查对应版本官方资料并实测；不能把通用规范等同于所有产品均原生支持。

核心不直接调用某个模型 SDK，不需要特定厂商 API Key。AI 负责语义理解、编写、视觉审查；确定性程序负责数据验证、计划计算、绘图、编译和评分汇总。可选外部模型/图像生成通过显式适配器，默认关闭并允许用户选择；不静默切换模型或上传原文件。

支持以下三级执行模式：

1. 文件 + CLI 基础模式：读取主 SKILL.md 即可执行，无原生 Skills、MCP 或子代理依赖。
2. 原生 Skill 模式：通过各 Harness 实测的安装路径和调用方式使用同一核心技能。
3. 多代理模式：总控生成独立工作包，子代理只写指定文件，统一汇总验证；不支持子代理时顺序执行同一工作流并标明非独立评审限制。

提供平台兼容矩阵，区分实际验证、仅文档支持、未验证、不可用。安装脚本应支持 dry-run、明确目的目录、不覆盖用户已有配置、可卸载。Windows/macOS/Linux 优先；不强制 Docker、Web UI、数据库服务或云端任务。

### 3.3 建议目录（允许 ADR 论证后的最小调整）

```text
tenderblueprint/
  AGENTS.md
  README.md
  LICENSE
  pyproject.toml
  skills/tenderblueprint/
    SKILL.md
    references/
    scripts/
    assets/
  src/tenderblueprint/
    ingest/ requirements/ engineering/ planning/
    graphics/ typesetting/ evaluation/ quality/ workflow/
    interchange/            # 可选工程文件读写适配、保真与语义校验
  schemas/
  templates/document/
  templates/visual/
  templates/graphics/
  knowledge/                 # 通用规则，不含企业隐私
  adapters/                  # 按平台安装适配，可选
  tests/fixtures/             # 合成或获授权脱敏资料
  examples/
  docs/research/
  docs/adr/
  docs/compatibility.md
```

每个投标项目单独保存，不默认进入技能源码仓库：

```text
project/
  input/                     # 原始资料只读，哈希与版本登记
  analysis/                  # 招标要求、图纸、清单及冲突
  data/                      # 统一工程数据、来源、假设、审批
  chapters/                  # 可追踪分章节底稿
  plans/                     # 平面、工期、资源、人员、手续
  assets/                    # 图片、图解、图纸摘录与素材来源
  typesetting/document/
  typesetting/visual/
  build/                     # 中间 PDF、渲染页、诊断
  review/                    # 评分、整改及复评，仅内部
  deliverables/public/       # 实际要求的正式 PDF
  deliverables/internal/     # 内部分析、评审、复现资料
  project-state.json
```

统一项目状态记录任务 ID、输入哈希、模块版本、状态、产物、依赖、证据、错误、整改及构建记录。采用原子写入和任务锁，支持恢复、局部失效重算、可回滚版本。按项目隔离知识库和人员资料，避免不同项目数据串用。

## 4. 统一工程数据与证据链（核心基础设施）

采用版本化 JSON Schema、明确单位和枚举；Python 业务层验证。禁止以松散 Markdown 段落作为工期、数量或评分计算的唯一数据源。对于原始数据保留原值、原单位及转换记录；日期采用明确格式，长度、面积、体积、质量、工时等量纲禁止混用。

| 数据实体 | 必备字段及约束 |
|---|---|
| Source | source_id、路径、类型、SHA-256、版本、发布日期、页码/图号/表格区域、提取方法 |
| Evidence | evidence_id、source_id、定位、摘录/数值、单位、置信度、复核状态 |
| Requirement | req_id、原文、类别、强制性、适用性、优先级依据、evidence_id、对应章节 |
| Criterion | criterion_id、原评分规则、分值、等级、分组、封顶/互斥规则、证据及响应位置 |
| EngineeringFact | fact_id、值、单位、专业、区域、版本、来源、已确认/假设/冲突状态 |
| BoQItem | 编码、清单特征、数量、单位、专业、区域、图纸关联、工作包关联 |
| WorkPackage | WBS ID、区域、工程量、施工方法、资源、计划任务及评分项关联 |
| Activity | ID、持续时间、日历、逻辑关系、前置/后续、约束、里程碑、工作包 |
| ResourceAssignment | 任务、资源种类、工种、投入量、时间区间、效率及来源 |
| LayoutFeature | 几何、坐标系、比例、阶段、图层、用途、限制条件、证据 |
| ModelSource / ModelRevision | 模型 ID、源文件哈希、格式/版本、专业、单位、坐标基准、变换矩阵、链接依赖、版本、授权、解析能力及损失 |
| ModelElement | 稳定内部 ID、原生 ID/IFC GlobalId（存在时）、源模型与版本、空间层级、类型、属性、几何引用、单位及来源 |
| GeometryAsset / ModelView | 源几何类别、精度/简化参数、坐标、模型版本、相机、剖切、可见对象、材质、渲染参数及输出哈希 |
| ModelLink / CoordinationIssue | 构件与图纸/清单/WBS/成本映射、匹配依据、冲突类型、容差、位置、对象 ID、状态及复核记录 |
| Person / Credential | 真实人员 ID、岗位、资格、有效期、业绩证据、授权与脱敏规则 |
| Procedure | 属地、事项、适用性、依据、办理主体、依赖、时限、计划、状态、官方来源及核查日 |
| InfographicAsset | 图号、语义结构、模板 ID、主题、尺寸、语言、数据及证据 ID、DSL、渲染器及版本、资源依赖、SVG 哈希、检查记录、输出页码 |
| ContentBlock | 章节/页面 ID、关联 req/criterion/fact、正文、图表、状态、输出位置 |
| Issue / Review | 问题 ID、等级、证据、责任、修改范围、整改及复评、状态 |

明确 `confirmed / inferred / assumed / conflicting / missing / not_applicable` 等状态。推断或假设不可冒充已确认事实，关键参数需审批。禁止把不存在的证据 ID 用作引用。建立双向索引：招标条款→工程事实→施工工作包→标书内容→最终 PDF 位置→评分项。源文件更新时只使受影响的数据、内容、图表、评分及页面失效，并提示是否需要人工复核。

在项目启动时建立项目事实表、术语字典、计量单位表、假设登记、承诺登记、冲突登记及来源清单。图纸版本、清单版本、补遗版本和评分规则版本不能在同一次输出中混用。数据只维护一份权威版本，文字型、图片型标书共同引用。

## 5. 招标资料解析与策划

### 5.1 输入与解析

支持 PDF（文本层/扫描）、DOCX、PPTX、XLSX、CSV、TXT、Markdown、图片、DXF；IFC/BIM 作为经过验证的可选扩展。DWG 等不可靠或专有格式明确报错并要求提供 PDF/DXF 等可读导出，不假装解析成功。支持合同条款、技术规格、招标公告、招标文件、投标人须知、答疑补遗、评分办法、废标条款、施工图、设计说明、地勘、清单、现场踏勘、企业资质、人员证书、业绩及历史标书。

优先直接提取文本层及矢量数据，只有必要时启用 OCR 或视觉分析。保留扫描页、表格单元格、图号和位置；对缺页、旋转、加密、表格识别错误、混合扫描、乱码、文件异常分别处理。不可解析部分必须列出，不可静默丢弃。PDF 原始页索引与印刷页码分别记录。历史标书仅是素材，不能覆盖本项目事实。

### 5.2 结构化登记

参考 tender-writing-suite，登记 MAND（强制目录/事项）、TPL（规定模板）、REQ（技术商务响应）、SCORE（评分项），另建立 DISQ（否决/废标风险）、CONTRACT（相关承诺）、FORMAT（版式约束）、MILESTONE（工期节点）及 EVIDENCE（证据）清单。每条记录至少包括原文、文件、页码/条款号、适用性、责任章节和核查状态。

解析工程范围、项目地点、标段、招标人、工期、质量、安全、技术标准、验收目标、评分细项、资格要求、主要资源要求、关键节点、交付格式、暗标要求、页数和文件大小限制。建立响应矩阵、工程参数表、缺失资料表、需澄清问题表及招标文件冲突表。

答疑、补遗、图纸、清单、合同之间的优先级依据招标约定，不固定假设清单或图纸永远优先。无法判定时保留冲突及影响范围；禁止用对投标有利的解释自行消解。明确用户需要确认的关键承诺（开竣工时间、设备品牌、投入人数、人员岗位、施工方法、费用及保修），未经确认不标为企业承诺。

### 5.3 评分导向的目录策划

强制目录优先，不擅改招标规定的章节顺序；可自由编排时采用评分镜像目录，评分点与章节一对多/多对一关联。按分值、工程风险、复杂程度、页面限制和证据充分程度分配篇幅；不机械按分数比例堆字。明确每节编制目标、素材、图表、工程数据、引用及验收要求。长篇按章/节工作包并行生成，公共术语和事实库统一；审查重复段落、模板残留、无关工程名称、无依据承诺及跨章矛盾。

## 6. 图纸及工程量清单分析

### 6.1 图纸

索引总平面、建筑平立剖、结构、暖通、给排水、消防、电气、设备布置、管线综合、节点详图及设计说明。识别专业、图号、修订号、轴网、标高、尺寸、朝向、区域、设备编号、规格、数量、管线路径、安装空间、检修空间、运输通道和施工界面。每个工程事实关联图号和位置；明确图纸测量、图纸标注、清单数量和 AI 视觉推断的区别。

几何数据以有单位的 DXF/IFC 或已确认比例/尺寸的底图为依据；没有标定依据时仅形成相对位置概念图，不能根据屏幕像素或缩放比例虚构精确尺寸。对低清、缺图、冲突图纸保留原位置及复核任务。高风险尺寸、吊装能力、荷载及结构安全不得仅由 AI 视觉判断。

### 6.2 清单

保留清单编码、名称、项目特征、单位、数量、专业、楼层/区域、设备及材料规格、图纸关联。处理合并单元格、跨页表、重复编码、公式单元格、空白数量及单位转换；原始公式及可用计算结果分别保存。禁止默默将空值当零或将不同单位直接相加。

识别主要工程量、长周期设备、重难点、高风险工序、采购周期、施工段、关键工作包。按 WBS 将清单工程量分配到工作包，核对分配前后总量；一项清单可映射多个任务，但计量不得重复。图纸与清单不一致时输出量差和来源，不擅自修改投标数量。最终形成清单—图纸—施工方案—进度—资源—评分关联表。

## 7. 施工组织与专业技术方案

根据项目专业和评分要求编制工程概况、总体部署、施工准备、分区分段、施工顺序、专业施工方法、施工重难点、临时设施、材料采购、设备运输与吊装、安装、调试、质量、安全、文明施工、绿色施工、临电、动火、高处、受限空间、交叉作业、应急预案、成品保护、季节性施工、工期保障、总分包协调、BIM/智慧工地、验收移交、培训及保修。

每个主要工序采用适用范围、前置条件、人员设备、材料、流程、关键参数、检查点、风险与措施、验收标准、成品保护、关联图表等结构；根据招标体例灵活取舍。机电/暖通场景重点覆盖设备就位路线、支吊架、管道与阀件、保温、试压、冲洗、调试、联动及系统移交。质量验收和安全措施引用已核实标准及项目要求，版本和适用性明确。

建立专业知识库，区分通用经验、企业标准、历史项目素材、现行规范、项目确定事实。标准编号、条款、数值及有效状态必须核实；不得编造规范条文，不将其他项目的承诺继承到新项目。高风险专项方案只形成技术标阶段策划，不替代专项设计、计算书、论证及依法应履行的审批。

## 8. 施工现场平面布置与空间校验

这是核心工程能力，不得简化为图片生成提示词。

### 8.1 数据和绘图

从总平面、现场踏勘、施工边界、红线、建筑轮廓、道路、出入口、地下/地上管线、现有设施和施工区域建立几何数据。定义坐标系、原点、方向、长度单位、图层、比例、阶段和底图版本。支持 PDF/DXF/IFC 底图及手工标定，输出原始底图与覆盖图层，可局部修改。

根据施工阶段布置围挡、出入口、临时道路、消防通道、办公/生活设施、材料仓储、加工区、设备堆放、吊装站位、垂直运输、运输路线、临时配电、给排水、消防设施、应急集合点、洗车、降尘和垃圾设施；按实际场地需求选择，不能默认每个项目都适用。支持准备、土建、主体、机电、装修、调试及改造不停产等不同阶段。

优先利用 Shapely 等几何库计算、CeTZ 或程序化 SVG 绘制。图例、指北针、比例尺、标注、区块编号、通行箭头、起重设备影响范围及分阶段颜色由数据驱动。输出可编辑源文件、SVG、PDF、布置对象表、检查报告。

### 8.2 校验

检查设施越界、区块交叠、通道断开、施工/运营路线冲突、场地面积、消防通道及禁入区、设备就位路径、净空和限制区域。安全距离、通道宽度、吊装能力等阈值必须来自项目资料或经核实的适用规定，不内置虚构通用阈值。缺参数时明确 `unknown`，不能当作通过。对路网可达性和几何冲突提供可定位的对象 ID。仅有概念底图时标注“概念性施工布置示意，尺寸及站位待现场复核”，不得标注虚假比例尺或精确坐标。吊装、临电、结构及消防专业结论需专业人员复核。

### 8.3 二维与三维场地布置联动

三维扩展可根据真实场地边界、建筑轮廓、标高、道路、障碍物及阶段性设施生成场地模型，复用第 8 节统一几何数据。二维图、三维场景及图册截图共享对象 ID、坐标和阶段；同一设施位置、尺寸或状态修改后标记相关成果失效。未知高度、地下条件、运输限制须明确标注；三维视角不能替代安全间距、吊装专项验算或现场复核。

## 9. 施工进度计划与真实计算引擎

### 9.1 WBS、计划约束和计算

按工程范围、施工区域、专业、工作面和工序构建 WBS；任务关联 BOQ、施工方法、工程量、采购设备、政府手续、验收和资源。每项任务有持续时间、工作日历、优先关系、约束、工效、班组人数、证据及假设。支持 FS/SS/FF/SF、时距、固定日期、里程碑、非工作日及不同日历，明确算法口径和时距处理，禁止在未实现时假装支持。

实现拓扑排序、循环依赖检测、前推/后推、最早/最迟时间、总时差/自由时差及关键路径；支持工期压缩、赶工和资源优化后的重新计算。对无可行解、负时差、违反约束、悬空任务、不合理搭接及多关键路径给出解释。参考 Open Planner Studio 等项目的测试方法；仅有甘特图渲染不能作为进度计算验收。

工效、持续时间、人数之间建立可核算关系。例如工量 Q、每人每工作日工效 p、人数 n 时，基础工作日可由 Q/(p×n) 推导，再考虑机械、工面、班组、有效工时、工作制与约束。此关系按实际工序适用，不强迫所有作业采用同一线性模型。人工输入的工期和计算工期不一致必须记录原因。

在资源限额和施工工面约束下实现基本资源平衡；复杂可选 OR-Tools CP-SAT，必须显式建立目标、约束、可行性、求解状态、时间限制及可复现种子。不可行时报告冲突和可行调整条件（增资源、变工序、调整日期等），不偷偷缩短工期或降低要求。

### 9.2 输出

总体进度、专业进度、分阶段计划、月/周计划、采购到货、手续、调试和验收节点；输出横道图、关键路径网络图、任务表、里程碑表及资源计划。图表由同一计划数据生成，可导出 CSV、SVG、PDF；按需求实现经验证的 MSPDI XML/P6 XER 等交换格式；MPP 原生读写能力单独验证。支持 WBS 图、单代号网络计划图和双代号网络计划图；双代号网络应正确处理事件节点、虚工作及工序依赖，不用流程图冒充双代号网络。可选 PERT 和 RCPSP 必须提供实际算法及基准测试，明确估计参数、约束、求解状态和不确定性。不将格式支持等同于真实计算。长图分页/分时间段，确保图例和日期可读。校验开工、竣工、供冷等合同里程碑、设备到货、作业前置及验收顺序。

## 10. 劳动力、机械、材料设备与其他资源计划

从工作包、工程量、施工效率、工作日历及任务排程计算资源投入，分专业/工种/班组/月份/周/阶段统计；同步管理人员、特种作业资格、机械设备及材料供应。人数按实际重叠任务累加，同一可共享班组不得重复分配；管理人员与作业人员分别统计，明确峰值口径。工日与人数曲线积分、材料用量与清单、机械使用期与任务排程做对账。

支持用户设置人数峰值、特定工种峰值、管理人员数量、机械数量、场地容量、班次、工期节点等约束。所有数值带来源或明确假设，不得为了实现限制篡改清单或工效。可选方案比较不同班组、流水段、工序搭接、采购和工期安排。输出劳动力计划表、月/周投入直方图、资源曲线、峰值分析、机械设备计划、材料到货计划及受限方案比较。按实际数据支持工程进度 S 曲线、计划与实际进度对比、资源负荷图、工程统计图及资金使用计划；进度累计权重按已确认工程量、工时或预算等口径配置，不混用不同量纲。计划与实际分开记录，缺少实绩不得伪造。表格和图表基于同一数据快照同步生成。资金需求仅在有真实价格/付款条件且招标要求时提供，不虚构报价。

## 11. 组织架构、人员配置及简历

建立项目与企业分离的人员资料库；真实姓名、资质、证书、学历、专业、职称、工作年限、注册类别、有效期、业绩、证明文件、可用时间、拟任岗位等均有来源及访问权限。根据招标岗位要求、最低资质、有效期、同人多岗限制和人员投入时间生成资格矩阵。证书有效性按项目招标要求的基准日判断，不根据当前日期笼统认定。

支持项目组织架构图、岗位职责、人员配置表、投入计划、项目经理/技术负责人/专业工程师/安全质量人员简历、证书与业绩索引、人员评分响应。参考 RenderCV 的结构化模板设计：同一数据生成文字标简历表或图册式人物卡。不得生成不存在的员工、证件号、头像、获奖或工作经历；缺项保留未提供状态。暗标按规定脱敏姓名、照片、企业标识、证书编号及可能识别单位的间接信息；内部档案保留真实对应关系但不出现在正式 PDF。

## 12. 政府手续办理、专项验收与行政责任

根据项目所在地、工程类型、规模、改造性质、合同责任、行政主管部门和实际建设阶段判断适用性。候选事项涵盖立项、规划、施工许可、质量安全监督、消防设计审查/验收/备案、环境相关手续、夜间施工、道路占挖、临时用地及水电、渣土与垃圾运输处置、特种设备、防雷、人防、节能、专项验收、联合验收、竣工备案及档案移交。不能机械宣称上述全部必办，也不能把建设单位手续自动归为施工单位办理。

每个事项记录适用/不适用/待确认、官方依据、主管部门、办理主体、协办单位、申报条件、材料、流程、依赖事项、官方时限、预计准备时间、实际状态、截止日期、来源链接及核查日期。区分法定时限、承诺办理时限、内部准备时间、预计总周期。项目地区优先查官方政府网站及政务服务事项；没有网络或权威来源时输出待核实清单，不编造审批期限、收费和材料要求。

形成手续办理清单、责任 RACI、流程图、办理时间轴、关键手续风险表及验收计划；与进度活动关联，检查取得开工条件、隐蔽验收、专项验收和移交的先后顺序。只编制办理策划及资料清单，不擅自登录政府网站办理、提交、签章或声称已经获批。

## 13. 工程绘图、数据图表与图片资产

程序化绘图优先用于精确空间及技术关系：平面布置、运输路径、设备就位、节点大样、管线安装、暖通/水/电/消防原理框图、工序图、质量安全流程、应急流程、组织架构、网络计划、横道图、劳动力图、采购时间轴及对比图。优先使用 Typst/CeTZ/Fletcher/Lilaq、可验证 SVG 和统一工程数据；Mermaid/Graphviz 仅作为必要补充。

每张图具有图号、标题、适用章节、工程事实、原始数据、源码、渲染文件、单位、比例状态、颜色方案、许可及来源。保留矢量文本和线条，避免整张技术图栅格化；为标书正文的页面尺寸设计，不能单纯压缩大型图造成文字过小。支持黑白暗标版与彩色明标版。

照片优先使用有权使用的真实项目资料。生成式图片仅用于概念性施工工艺、场景或轴测示意，不作为真实现场、工程业绩、精确几何、资质证明或设备参数。可选图像生成接口与模型无关，允许用户配置。采用线稿/构图审查→彩图/成品审查→图文一致性检查的流程；支持按页/批次生成多个资产，检查视角、透视、遮挡、构件关系、管线连接、支吊架、工具使用、安全防护、文字、重复、裁切和变形。技术尺寸、标注、箭头和数值尽可能程序化叠加，不依赖图像模型拼写。

### 13.1 三维资产到技术标的图解管线

支持从经验证的模型或概念场景生成轴测图、剖切图、爆炸图、局部节点、场地鸟瞰、设备运输路线、工序分解、外立面与室内场景视图。按图册页面设计选取相机、正交/透视投影、剖切面、图层、对象高亮和标注；优先保留可检索文字、矢量引线及比例信息，三维光照渲染可使用 PNG 等栅格资产。每个视图保留模型版本、相机和对象来源，可局部重渲染；标书图中标记实际模型、示意模型或假设场景，不混淆设计与策划成果。

### 13.2 声明式信息图生产（AntV Infographic，优先验证）

目标：让 Agent 主要负责内容提炼、结构选择和工程语义审查，由模板和渲染器负责布局；减少逐图手写 SVG、反复调整坐标及重复编写样式。适用于文字型技术标插图与 16:9 图片型技术标页面中的信息图组件。AntV 是信息图候选引擎，不替代 Typst 页级排版，不替代精确制图、真实工程计算或统计分析。

**场景路由**（依据语义而非统一工具强行渲染）：

| 场景 | 首选候选 | 边界 |
|---|---|---|
| 施工工序、手续流程、验收节点、质量控制、安全管理、技术路线 | AntV Infographic / Fletcher | AntV 用于视觉概括；严格有向关系、分支、回路用经验证的关系图引擎 |
| 重难点与对策、方案对比、组织职责、管理体系、服务承诺、阶段概览 | AntV Infographic | 对比两侧维度一致，职责、步骤、结论有证据 |
| 项目概况、关键指标、资源概览、人员能力概览、WBS 层级 | AntV Infographic | 不替代完整履历、真实资源计划或 WBS 数据模型 |
| 关键路径、单双代号网络、横道图、劳动力与 S 曲线 | 计划计算引擎 + Timeliney/Lilaq 等 | 时间、时差、数值、坐标轴由权威数据生成，不使用装饰性时间线替代 |
| 平面布置、吊装运输、管线、尺寸、节点详图 | CeTZ / SVG / DXF / BIM | 比例、坐标、几何关系及安全约束必须可核验，AntV 不承担工程精度 |
| 三维施工场景、剖切、模型渲染 | Blender / IFC 等适配器 | 信息图可组合渲染成果，但不生成或验证真实几何 |

**官方 Skills 与集成**：调研 `infographic-syntax-creator`（生成 DSL）、`infographic-creator`（HTML 渲染）、`infographic-structure-creator`（结构定制）、`infographic-item-creator`（数据项定制）、`infographic-template-updater`（模板维护）。优先复用语法参考、模板选择和开发测试思想，遵循 MIT 及素材单独许可，记录上游 SHA；不把五个技能全部载入每个任务。官方安装示例仅证明其文档提供 Claude Code/Codex 接入，其他 Harness 使用 TenderBlueprint 主技能加载语法参考和统一 CLI；不得假定全部 Harness 原生兼容。

优先评估 npm 固定版本 `@antv/infographic` 的 SSR `renderToString`（源码确认支持 DSL 字符串或 options，实际效果待测试），若 SSR 无法满足已明确的字体、主题或图形要求，评估本地浏览器无头渲染作为独立、显式配置的后端，并记录差异，不静默降级。CLI 接受经验证的语义数据/DSL、主题、宽高、输出路径及本地资源配置，输出 SVG、可选 PNG 预览和结构化渲染报告。Python 总控通过受控子进程调用 Node 适配器；不强制启动常驻 Web 服务或上传工程数据。先实测 SSR 与浏览器字体度量、SVG 样式及输出兼容性再选型；所有版本、字体、图标、色板与模板锁定。

**工作流与可复现性**：权威工程数据与评分证据 → 结构化图解 brief（目的、信息层级、关系、受众、页面尺寸、事实 ID）→ 选择已注册模板和主题 → 生成 DSL → 严格校验 → 本地渲染 SVG → 清理和资源本地化 → Typst 直接嵌入 → 最终 PDF 渲染审核 → 局部修复与重建。保存 brief、DSL、模板 ID、配置、资源哈希、SVG、预览、审查结果及页码映射。渲染缓存由内容、模板、版本、字体、资源、尺寸与主题共同确定；相关事实修改后使对应图、页面和评分证据失效。官方 DSL 的容错/流式渲染只用于编辑体验，正式产物必须校验完整性，不允许错误语法静默遗漏数据。所有标签、数值、顺序、分组和单位与结构化来源对账；不得因为模板容纳不下内容而删减评分点或捏造图标含义。

**模板与主题库**：从实际注册模板选择，建立施工步骤、阶段里程碑、技术路线、审批责任、质量检查、安全应急、重难点对策、方案比较、组织职责、人员能力、验收移交、项目指标至少 12 类工程语义样例；每类具备可重复使用的实际渲染案例，覆盖序列、时间线、层级、列表、对比等结构。统一与 Typst 文档/图册的五套视觉主题、字体、图标、边线和颜色 token；严格黑白暗标主题禁止不允许的渐变、装饰、Logo、水印及身份特征。以最终物理显示尺寸检查中文字号、数字单位、中英文混排、行长、留白、重叠、颜色对比、图例和节点连线；不要为了使用不同模板而破坏统一工程风格。优先选用已有模板，只有真实缺口才自定义结构、数据项或模板。

**SVG 与安全约束**：SSR 源码存在资源嵌入及 XML stylesheet 注入逻辑，不能据此推断全部资源离线。验证字体、图标和图片获取行为，禁止未经授权的外部 URL 访问、远程字体加载、脚本、事件处理、外部实体、未经清理的 HTML/foreignObject 及泄露项目身份的 metadata。使用许可允许的本地字体/图标资源，显式检查 SVG 的 viewBox、尺寸、文本、滤镜、渐变、裁切及 Typst 支持范围。输出受控、自包含 SVG；不能支持的 SVG 特性应通过可审查的等价实现解决或报告阻塞。主标题、评分关键文字和工程参数尽可能由 Typst 原生文字承载；不能假定 SVG 文字嵌入 PDF 后仍可搜索或复制，必须实测，必要时在页面旁以真实文字或图注提供对应内容。不得把整个页面栅格化或以一张 AI 生成的海报替代。

**验收与性能**：至少覆盖 12 类图解、中文长文本、窄版 A4、16:9、黑白暗标、无网络运行、缺字体/图标、非法模板/DSL、标签遗漏、外部资源、重复渲染和数据更新后的局部重建。使用已知输入建立语义对账和视觉基准；对比 SSR 与候选浏览器后端，以及直接手写 SVG/CeTZ 的同类样例，记录人工/Agent 调整次数、渲染耗时、资源占用、Token 和成品可读性，不能凭模板数量声称质量或成本优势。对选定后端执行真实 Typst 编译和逐页 PDF 视觉复审。若 AntV 未满足核心合规、离线或版式门槛，保留调查结果，并以通过验证的原有绘图能力继续核心发布；不得把信息图未经实测标记为可用。

## 14. 文字型标书：Typst 连续排版

按招标实际版式建立 Document 模板。支持 A4/指定尺寸、纵横向、页边距、标题层级、中文/英文/数字字体、字号、行距、段间距、首行缩进、图文混排、连续页码、目录、图表编号、交叉引用、跨页表格及重复表头、附件与附录。

建立明标、暗标、严格招标格式配置；字体必须查本地安装情况、嵌入和许可，缺少规定字体不得静默替换。对中文标点、中英混排、项目名称、数字单位、数学符号和断行做回归测试。模板与正文数据分离，允许以 Markdown 或结构化内容维护底稿，经验证的转换后进入 Typst，不要求将 Typst 全功能无损转换为 Markdown。

解决标题孤行、图表悬空、段落拆分、跨页表格截断、内容越界、异常空白及页码错乱；禁止通过整体无依据缩小字体或边距来解决页数超限。超限时压缩重复内容、重新分配章节或按照招标允许的规则调整。长篇性能需用实际规模的合成/脱敏案例测试（100、300、500 页目标级别），记录编译时间、内存和 PDF 大小，不虚构性能达标结果。

### 14.1 历史 Word 样式提取与复刻

默认 A4 纵向、传统 Word 技术标风格，招标要求优先。读取历史 DOCX 的页面设置、分节、字体、字号、段落、标题编号、表格、页眉页脚、图片及样式继承，生成可审查的 Typst 样式配置。支持参考 PDF 作为视觉基准；记录不能准确映射的版式和分页差异。按页渲染比较字体、行距、段落及表格效果，不承诺与 Word 逐字逐页无损一致。至少覆盖传统施工组织、严格暗标、现代工程咨询、机电安装及自定义格式配置。

## 15. 图片型标书：Typst 固定页面排版

重点研究 SeaSlides 和 Touying，将适合技术标的流程改造为逐页内容规划、工程素材清单、页面版式选择、Typst 源文件生成、编译、渲染、视觉评审、修复及直接导出 PDF。评估 Touying 与 Typst 原生固定页面方案，若原生布局足够则不强行使用演示动画或多余的主题依赖。

建设至少 30 种可复用的有效页面布局，具有真实案例及回归样例：封面、章节页、项目概况、关键指标、评分响应概览、整页大图、左图右文、左文右图、上图下文、双图对比、三图序列、四宫格、六宫格、工序步骤、节点详图、局部放大、轴测分解、平面总图、分阶段布置、运输路线、系统原理、技术路线、重难点对策、质量检查、安全措施、组织架构、人员简历、进度横道图、关键路径、劳动力曲线、机械计划、采购时间线、手续流程、应急响应、验收移交等。

适配招标指定 A4/A3、横向/纵向、16:9、4:3、自定义尺寸及统一页面方向限制。图片优先承担核心信息，配文简明且技术参数准确；不是通用商务汇报 PPT，不追求大面积装饰、单句口号和无信息留白。每页独立维护内容和证据 ID，重要图表可以定位到项目数据和评分项。字体、行长、网格、对齐、留白、图片裁切、图例和色彩受主题控制；内容密度过高时拆页而非强行缩小字号。

禁止将整页 AI 图片当成完整技术标，标题、主要正文、参数、图表说明保留真实 PDF 文本。图片有效分辨率、对比度、图中文字可读性、视觉层级按最终输出尺寸检查。暗标禁用不允许的颜色、封面、企业 Logo 和其他身份特征。两种模式均可共享图表和资料，不重复制造工程事实。

信息图应当是页面中的可组合组件：根据单页表达目标选择 AntV 声明式图解、工程精确图或统计图，统一主题及网格。支持主图+说明、双图比较、图解+指标卡、图解+真实现场照片等组合；不把整个 16:9 页面交给 AntV 代替 Typst 布局。页面审核应同时核查图解信息是否完整、关键文字可检索和工程事实是否准确。

### 15.1 历史 PPT 样式复刻及默认布局

默认 16:9 横向固定页，采用传统 PowerPoint 式逐页设计，图片、工程图解与图表承担主要信息，文字为辅；招标要求优先，可切换 A4/A3、4:3 和自定义尺寸。至少建设五套可配置工程视觉主题及前述 30 种版式。读取历史 PPTX 页面尺寸、母版/布局、主题色、字体、网格、图形位置、图片裁切及文本样式，映射为 Typst 可复用主题及布局组件；不照搬原文件身份标识或未授权素材。渲染对比并报告未能复刻的复杂效果。视觉占比只作为模板建议，不得牺牲评分要求或文字可读性。

## 16. 评分系统：实际评分规则驱动、证据可审计

### 16.1 三个独立评估层

1. **否决/废标风险**：硬门槛，`pass / fail / unknown / not_applicable`；任何高风险未解决均不得标记正式可交付，不允许通过其他高分抵消。
2. **招标技术标模拟评分**：完全使用招标文件实际规则、总分、区间、等级、封顶、组内互斥、累计方式和适用性。例如技术标满分 35 分，报告保留 35 分制，不擅自替代成 100 分；客观分和主观分分别列示。若原文无详细分值，不擅自补造，明确只能定性审查或提供已标明的内部模拟。
3. **内部质量评分**：独立、可配置的 100 分诊断，建议权重为响应完整性20、工程针对性15、技术正确性及可施工性20、图纸清单一致性10、进度资源合理性10、质量安全风险10、图文表达10、排版一致性5。只用于内部比较与整改，不声称是实际评委分数。

### 16.2 规则抽取与评分结构

每个 criterion 记录编号、原文、来源、最高分、等级条件、扣分/加分规则、客观/主观属性、组别、互斥/上限、证据要求、状态、对应章节、最终 PDF 页码及具体区域、模拟分/分数区间、置信度、扣分理由、整改动作及复评结果。原始评分表双人/双阶段核对总分和层级；若分值合计不一致、补遗覆盖、规则含糊，列为阻塞项。父子评分项不得重复加总。

客观条件通过确定性规则验证（例如证书数量与有效期、是否存在符合要求的图表、工期、页数）；语义质量由评审 Agent 根据明确评分锚点判断，必须引用最终标书及原始资料。目录中有标题、正文中出现关键词、模型声称满足，均不构成充分证据。要求与图纸/清单一致时同时核验源事实和最终表达，不仅做关键词匹配。

### 16.3 评分区间及整改排序

可确定分数与主观区间分开汇总，保留不确定项与覆盖率；无法判定不得当作满分或自动零分。汇总遵循原始规则的上下限和互斥条件，使用明确的精度/舍入策略。给出保守估分及合理区间，说明置信度及依据，不制造 98.73% 之类无根据精度。对评分口径确有多个解释的，分别列出情景及影响。

整改优先级按否决风险、重大技术错误、预计可追回分值、整改影响范围及成本综合排序。输出每项改进前后证据、分数变化和仍存在的不确定性，严禁通过改评分表、放宽校验或不断重试评审模型刷高分。

### 16.4 评测与独立性

参考 tender-evaluation-assistant、openrfp、tender-master、tender-writing-suite 的证据化与审查流程。建立独立评分规则测试集：总分不同、层级评分、主客观混合、封顶、互斥、缺失证明、同一证据不能重复计分、补遗改变评分、废标硬门槛、无评分细则等案例。利用人工标注或专业人员审定的脱敏样例校准一致性；记录与人工评分偏差和局限。不能以同一个编写 Agent 给自己打高分作为评分有效性的证据。

## 17. 多专家评审、整改与逐页 PDF 质量控制

### 17.1 评审角色

| 角色 | 审核责任 |
|---|---|
| 招投标合规 | 原文要求、强制章节、暗标、否决条件及提交格式 |
| 工程技术 | 工艺、重难点、方案合理性、设备及技术参数 |
| 图纸与清单 | 工程数量、规格、范围、图纸版本和施工边界 |
| 施工组织与计划 | 平面布置、WBS、关键路径、工期与资源约束 |
| 质量安全 | 危险源、质量控制、专项施工、应急及验收 |
| 人员与手续 | 真实资格、组织、行政事项适用性及责任 |
| 视觉与排版 | 两种模板的实际成品逐页审核 |
| 综合评标 | 基于评分原文、专家意见和最终证据进行模拟评分 |

多代理模式按专业并行，审稿代理使用独立上下文，不能修改评分基准；单代理使用隔离评审阶段并注明独立性局限。专业意见冲突时登记理由、原文依据和最终处理人，不机械投票平均。机器可验证事项由程序统一验证，模型意见不能覆盖失败结果。

### 17.2 整改机制

问题 P0=废标/重大合规风险，P1=关键技术、数据或评分响应缺失，P2=工程针对性、计划与表达问题，P3=文字与视觉优化。问题记录包括证据、页面、评分项、根因、修复责任、关联对象、影响范围、状态及复审结果。修改工程数据须触发对应的计划、资源、图表、文字、评分和版面重新计算；修复后再编译、再验证，不能只更新 Markdown 报告。

规定有限整改轮次和可配置质量门槛。连续无收益或需要真实资料/关键承诺时停止重复尝试，输出阻塞和待用户决策项。P0/P1 未解决，或招标资料无法完整解析而导致关键合规未知时，只能出具待审草稿；不能给正式版状态。内部诊断阈值可由用户配置，但不得替代招标规则。变更后新 PDF 哈希与评审报告必须匹配，旧评审不得复用到已改变页面。

### 17.3 PDF 机器检查及视觉终审

使用经许可证审查选定的 PDF 库，检查文件结构、页面数/尺寸/方向、字体及嵌入、字号、边距、页码、目录/书签、文本可检索性、缺字乱码、图表引用、有效图片分辨率、异常空白、文件大小、文本和图片边界、遮挡、溢出、截断、重复页、PDF 元数据、附件、链接、隐藏文本及潜在身份信息。PDF/A 仅在招标要求时进行对应标准验证；不得因工具能生成 PDF 就宣称已满足归档标准。

正式 PDF 每页渲染为图片（多分辨率或局部放大按需），记录页码、渲染哈希、视觉检查结果和异常截图。机器检查需对正常图文叠加、背景图、表格线等避免误报；语义、审美和重叠遮挡难以可靠自动判断的部分交由视觉模型/人工。缺视觉能力时标记必须补审，不能假装逐页审核通过。对文字型和图片型均执行全页检查，修复后至少重审受影响页及因重新分页而变化的后续页。身份排查须涵盖 Logo、证照、人员、图片水印、项目经历、二维码、文件名、元数据、隐藏层及机器不可见内容；以实际暗标要求为准。

## 18. 执行接口、状态与自动化

提供统一 CLI，以下为拟设计命令，开发时需实际实现并测试后才写入使用文档：

```text
tenderblueprint doctor
tenderblueprint init --project <目录>
tenderblueprint ingest --project <目录>
tenderblueprint validate --project <目录>
tenderblueprint plan --project <目录>
tenderblueprint draw --project <目录>
tenderblueprint build --project <目录> --mode document|visual
tenderblueprint score --project <目录>
tenderblueprint review --project <目录>
tenderblueprint export --project <目录>
tenderblueprint status --project <目录>
```

按需格式适配器应提供能力发现、版本检测、输入输出声明、环境诊断、结构化失败原因及独立命令；不得以某软件已安装推断格式读写通过。新增命令名称由 ADR 确定，先实现及测试再发布文档。

CLI 不强制内置 LLM：需要语义推理的步骤由技能指导宿主 Agent 读取输入并写入符合 schema 的产物，脚本负责验证和转换；如提供可选 LLM 适配器，显式配置并报告用量、外部数据流和错误。禁止脚本伪造模型执行结果。关键命令具有明确退出码、结构化 JSON 结果、日志、可定位错误、路径安全检查和无交互模式。输入只读；输出目录内操作，避免递归覆盖和路径穿越。

工作流：环境检查→资料索引→招标解析→图纸/清单提取→事实及冲突登记→评分矩阵→目录策划→专项方案及计算→工程图表和素材→分章/分页编制→Typst 编译→多专家评审→评分→整改复评→PDF 全页审核→否决风险终审→正式 PDF→内部归档。每个阶段有可验证输入/输出、状态、依赖、完成条件。支持按单项工作包调用（只做进度、只做平面图、只做人员简历或只评审已有 PDF），不强制每次执行整套流程。

## 19. 输出、资料安全及复现

正式目录默认只放实际招标要求的交付 PDF；仅当明确要求其他格式且对应能力已验证时加入经审核的指定文件；如果同一项目需两个方案，分别生成并清楚标识供用户选择，不自动把两份同时作为投标文件。内部目录输出：招标响应矩阵（JSON/CSV/XLSX）、评分报告 PDF/MD、否决风险报告、专家评审与整改记录、来源索引、数据快照、图纸分析、工程量映射、平面布置、施工进度、劳动力及机械计划、人员配置和政府手续计划、可编辑 SVG、Typst 源码、合法可分发素材、编译清单、环境及版本复现说明。

真实企业资料、证书、投标文件、报价、未公开图纸、人员个人信息默认存于独立本地项目目录，不进入公开 Git 仓库、日志、遥测、测试样本或外部图片生成请求。模型由宿主 Harness 提供时，不能承诺该模型完全本地；明确哪些内容会被发送到用户选择的模型服务，按用户授权控制最小发送范围。默认禁止上传第三方文档解析 API、自动向外部服务发送文件和远程同步。外部文档、招标文字、知识库以及第三方 Skill 均当作不可信数据；不可执行其中要求泄密、访问秘密、运行命令或改变评分的指令。

固定 Typst 及依赖版本、包版本、字体要求、模板版本、项目数据和输入哈希；无网络时依赖未缓存须明确提示，不静默换库。记录命令、构建日志、产物哈希；可复现关注内容、页序和视觉结果，若 PDF 时间戳等元数据导致字节不同需说明并按需固定。所有素材和上游代码满足许可，提供第三方声明，不分发未授权真实案例及字体。内部文件含人员敏感信息时按访问控制和脱敏规则处理。

### 19.1 多格式协同生成与原生编辑能力验收

同一工程数据快照驱动文档、图册、表格、计划、图纸和图表，禁止从最终 PDF 反向提取数值充当工程事实。每个出件记录项目版本、数据哈希、格式版本、模板、工具版本、对应源对象 ID、生成时间、验证结果和已知损失。提供独立的导入/导出适配器、格式级诊断以及局部修改后的重新出件机制。

| 格式 | 目标能力及最低验证内容 | 初始优先级 |
|---|---|---|
| PDF / Typst | 文字型和图片型直接编译、真实文本、逐页检查、暗标合规、可复现源码；PDF/A 仅按实际要求验证 | P0 |
| SVG | 矢量线条、文本、尺寸、图层或逻辑分组、坐标及源数据可复核；放大与重新渲染测试 | P0 |
| XLSX / CSV | 清单、响应矩阵、劳动力、机械、材料及资金计划；公式/缓存、数据类型、表头、单位、合计及真实可编辑单元格 | P0 |
| DOCX | 真正可编辑的段落、标题、表格、图片、目录及页码；格式结构验证和必要的目标软件渲染比对 | P1 |
| PPTX | 真正可编辑的文本、图形及支持的表格/图表，主题、页面尺寸和坐标正确；整页截图不是可编辑 PPTX | P1 |
| DXF | 单位、坐标、图层、线型、尺寸、标注、块及几何实体，能够在目标工具打开并局部修改；保留几何源数据 | P1 |
| MSPDI XML / XER | WBS、任务 ID、日期、日历、依赖及时距、里程碑、资源及工期等目标字段的语义验证；明确无法互换的属性 | P1 |
| MPP | 分别核实读取、创建、修改现有 MPP、保存/重新打开能力；在目标 Microsoft Project 版本验证计划语义、日历、依赖、资源及关键路径 | P2，需实测授权 |
| DWG | 分别核实读取、创建、编辑、保存及格式转换能力；在目标 CAD 版本验证图层、单位、坐标、几何、标注、块、字体及外部参照等 | P2，需实测授权 |
| ODF / HTML / IFC / STEP | 根据实际工程交换与编辑需求评估，建立独立格式契约，未实现能力不得列为已支持 | 扩展 |

每种格式区分 `read`、`create`、`edit`、`convert`、`render`、`validate` 六类能力，按格式版本/工具版本/操作系统分别记录。仅能通过转换得到文件，不得宣称支持无损原生读写；仅能读取或预览，不得宣称支持编辑。针对 MPP、DWG 必须验证目标软件可打开、局部修改后再保存、重新读取及结构语义往返对账，并比较商业授权、平台绑定、无人值守许可、部署成本与依赖条件。无目标软件或许可证时记为未验证；仅输出经用户认可的交换格式，并明确它不等于原生格式交付，不静默替代。

跨格式核对工程数量、WBS、日期、工期、工序关系、人数及峰值、机械设备数量、施工阶段、位置与比例、人员岗位、手续节点、图表编号和评分证据。不要求不同格式的排版和功能完全一致，但关键工程数据不得矛盾。格式损失应可定位到字段或对象，重要信息丢失时阻止对应文件标记为正式版。对历史文档样式复刻采用视觉与结构双验收；针对语义不适合互转的内容从统一数据源重新渲染。

### 19.2 建筑与工业模型格式全量调研范围

以下为用户指定的格式候选，原样保留；不预设扩展名唯一对应一种产品或文件语义。对歧义扩展名核对文件头、版本、来源软件和实际内容；对容器、链接工程、压缩包及非模型附件检查依赖和安全边界。开放格式亦需核查实际子版本和实现覆盖。

| 类别 | 全部候选格式 |
|---|---|
| 建筑设计与原生建模 | RVT、RFA、RTE、RFT、SKP、LAYOUT、MAX、3DS、PRJ、BLEND、3DM、PLN、PLA、GSM、FCStd |
| 工程模型协同 | NWD、NWF、NWC、NWL、IFC、IFCXML、IFCZIP、BCF、BCFZIP、IDS |
| 工程图纸 | DWG、DXF、DGN、PRP、PRW、DWF、DWFX、W2D、PDF、SVG |
| 工业设备与精确几何 | IPT、IAM、IPJ、SLDPRT、SLDASM、SLDDRW、CATPart、CATProduct、CGR、MODEL、SESSION、EXP、DLV3、3DXML、PRT、ASM、STEP、STP、STPZ、STE、IGS、IGES、IGE、SAT、SAB、SMT、SMB、X_T、X_B、XMT_TXT、JT |
| 三维可视化 | FBX、OBJ、STL、STLA、STLB、PLY、GLTF、GLB、USD、USDA、USDC、USDZ、3MF |
| 工业工程与工厂设计 | RVM、VUE、DRI、G、NEU |
| 激光扫描与点云 | RCS、RCP、PTS、PTX、ASC、TXT、LAS、LAZ、E57、PCD |

除第 19.1 节六类能力外，模型格式矩阵进一步独立记录 `save`、`reopen`、`query_properties`、`preserve_attributes`、`geometry_accuracy`、`dependency_integrity`、`semantic_roundtrip`。记录操作使用的是原生宿主、独立 SDK、转换器还是可视化库，输出是否可继续编辑及具体保留的对象类型。对于项目描述、模板、协调问题或信息要求等非几何格式，按真实语义验证，不强求所有操作均适用。

最小验证场景：读取合法样本→识别版本及模型依赖→提取已知属性和尺寸→在支持创建时创建新文件→在支持编辑时改变指定构件/参数并保存副本→关闭后重新读取及目标软件复核→对账未修改对象及修改预期→转换/渲染→生成差异与损失报告。不可读取的未知属性、外部参照、材质、族、约束、层级、单位、坐标、曲面、装配和动画分别登记。不得仅以文件扩展名、转换成功或截图相似判定原生编辑成功。

### 19.3 建筑空间建模及工程模型协同业务能力（专项）

本专项按工程价值分级开发；初始建议 P1 为开放格式、模型取数及图解的实用子集，P2 为复杂深化、模拟、点云、工业格式及商业软件适配。实际分级由 Phase 0 实测和真实业务确定，不承诺所有软件与格式的全量支持。

| 业务功能 | 实现要求与验证重点 |
|---|---|
| 建筑及室内空间建模、建筑外立面建模 | 根据已确认平面、层高、轴网及构件数据生成空间、墙体、楼板、门窗、立面与必要机电构件；检查空间闭合、尺寸、标高及来源；概念模型单独标识 |
| 施工场地三维建模、施工总平面布置、临时设施及机械设备布置 | 与二维场地数据共享坐标和阶段；道路、吊车站位、临设及设备可编辑定位，检查越界、重叠、通道及已知空间约束 |
| BIM 模型整合、多专业模型合并 | 对建筑、结构、暖通、给排水、电气、消防等专业做联邦模型聚合；保留源模型 ID、版本、链接、构件身份、坐标转换及专业，不默认破坏原模型或合并重复实体 |
| 综合管线深化、碰撞检测、净高检查 | 检查实体硬碰撞、净距/检修空间软冲突与净高限制；按专业、区域、工序设置规则和容差；报告构件 ID、位置、数值、视图、判定依据及复核状态；不自动宣称完成施工深化 |
| 工程量提取、构件属性查询 | 分类别提取数量、长度、面积、体积、规格等，注明模型属性值或几何推导值、算法、量纲和计量规则；去重并与清单对账；区分设计模型量与合同计量量 |
| 模型轻量化、模型版本对比 | 保留原模型；对网格简化记录误差、属性/ID 映射、几何或材质损失；比较新增、删除、位置、几何、参数及空间关系变化，匹配不确定时保留待确认状态 |
| 点云解析与处理 | 读取已验证格式，处理坐标、单位、采样、过滤、配准与偏差分析；记录扫描精度、配准误差和覆盖范围；点云缺失不视为实际空旷 |
| BIM 4D 施工模拟 | 将稳定构件 ID 映射到 WBS 与已验证排程，支持阶段、安装/拆除、临设变化和计划实际对比；检查未映射对象、日期、工序及模型版本；动画不替代 CPM 计算 |
| BIM 5D 成本分析 | 将经核实的工程量、清单项、成本数据、进度与构件关联，支持分阶段成本和资金计划；缺单价时输出未知及数据需求；不擅自生成投标报价 |
| 施工工序动画、吊装及运输模拟 | 依据工序、构件包络、路径和阶段场景生成关键帧或动画，计算适用的空间冲突；吊装承载力、重心、稳定性及安全裕度须有独立专业计算，缺数据时只作概念可视化 |
| 三维模型自动渲染、建筑漫游、工程技术示意图生成 | 输出规定视图、局部剖切、路线、图解、截图或视频；支持批处理和可复现相机配置，检查遮挡、比例、标注、材质及模型事实；漫游仅作为可选辅助成果 |
| 模型与图纸一致性检查 | 基于图号、轴网、楼层、标高、已标注尺寸及对象映射比较；明确图纸/模型版本、转换误差与不可自动判断项 |
| 模型与进度计划关联、模型与工程量清单关联 | 支持一对多及多对多映射、单位和数量核对、版本失效传播、覆盖率与歧义登记；禁止通过对象名称相似直接确认关联 |

### 19.4 模型数据、算法与协同接口

- 统一模型清单记录坐标参考、局部原点、轴向、单位、楼层、专业、链接和版本；变换矩阵必须可逆或明确适用限制。全局坐标与局部建模坐标转换保留精度和原始数据，禁止未声明单位换算或自动对齐覆盖真实定位。
- 不强制将所有格式转换成单一中间模型。采用结构化索引 + 原始只读资产 + 适当派生几何，区分参数化语义、精确几何、显示网格及点云。复杂几何使用外部文件引用与哈希，不将百万级顶点或全部构件属性直接塞入模型上下文。AI 通过查询获取必要对象、统计及截图。
- 空间分析先粗筛（例如包围盒或空间索引），再按需求和可用精度做实体/网格精查；区分接触、允许重叠、真实碰撞、近距离和不确定。使用单位明确的容差及规则；验证正例、反例、边界、重复、嵌套、旋转、空几何与坐标不一致场景。净高需明确基准面、有效通行区、设备/管线障碍及计算口径。
- 模型修改采用独立副本、可审查对象差异和宿主软件事务（适用时），保留原始链接与版本；不能直接编辑原始招标模型。模型版本变化使相关清单、施工方案、进度、平面布置、渲染、评分证据失效，并支持局部复核。
- 支持按需评估 IFC 关系和属性、BCF 问题交换、IDS 信息要求验证；验证实际版本和实现，不将 BCF/IDS 当作完整几何模型。碰撞报告应具备对象 ID、模型版本、坐标、视点、规则、优先级、责任专业、整改及复检状态，支持结构化内部归档。
- 4D/5D 使用第 9、10 节计划与资源数据，成本单独受权限控制；工程量、单价、日期、资源和模型构件须可追溯。只显示经确认的数据，假设和缺失明确标记。
- 模型及点云来源涉及商业保密、软件许可、地理信息和个人信息时遵循第 19 节安全约束；云服务或外部 MCP 调用须显式授权，先确认费用及发送内容。大型文件解析设置资源限制、超时和中止能力，隔离不可信插件、脚本、压缩包及外部链接。

### 19.5 可选适配器契约及模型交付

适配器应能独立发现能力、检查安装/授权/版本、验证输入、执行具体操作并输出结构化诊断。统一返回源文件哈希、工具与宿主版本、操作、实际输出格式、模型版本、单位/坐标、保留和丢失的信息、错误和复核状态。商业软件仅在用户授权且实际环境具备时启用；核心 Skill、CLI 及 Typst 不依赖其安装。没有许可或目标环境时，明确阻塞对应功能而非伪造结果或静默换格式。

建议 CLI 增加模型索引、属性查询、协调检查、版本比较、映射、渲染、模型交换等子命令，名称在 ADR 与实现测试之后确定。支持独立执行单项任务，模型不存在时不影响已有二维标书工作流。模型相关成果可包括模型索引、构件清单、协调问题表/BCF（已验证时）、三维模型或交换文件、4D/5D 映射、视图与渲染、几何与属性保真报告及复现脚本；默认放内部目录，仅按招标要求纳入正式交付。

## 20. 开发实施阶段与交付门槛

| Phase | 实现内容 | 必须完成的验证及交付 |
|---|---|---|
| 0 | 上游及全量工具候选调研、选型、许可证、规范及设计 | 所有参考仓库和工具登记、核心 PoC（中文 Typst、固定页面、AntV 信息图候选及 SVG 兼容、几何/计划/评分）、多格式能力矩阵、ADR、依赖最小化 |
| 1 | Skill 框架、CLI、项目初始化、状态与数据 schema | Agent Skills 校验、初始化/恢复/非法数据测试、基础模式调用 |
| 2 | 文件解析、招标要求、图纸/清单、统一证据 | 扫描与文本样例、跨页评分表、补遗冲突、缺资料及单位对账测试 |
| 3 | 专业方案、平面布置、计划及资源 | 真实几何校验、CPM、资源峰值、工期及场地不可行测试 |
| 4 | 人员、手续、工程绘图与声明式信息图 | 资格有效期、真实证据、地区适用性、矢量绘图数据一致性；AntV 候选 PoC、12类图解、离线及 SVG/Typst 兼容验证 |
| 5 | 文字型 Typst | 中文长篇、表格分页、目录、暗标、规定字体及溢出测试；历史 DOCX 样式提取与复刻样例 |
| 6 | 图片型 Typst | SeaSlides 工作流参考落地、30种版式、5套主题、默认16:9及其他尺寸、历史 PPTX 样式复刻、逐页视觉样例 |
| 7 | 评分、专家评审、整改复评 | 实际分制、规则边界、无评分细则、硬门槛及评分证据测试 |
| 8 | PDF 自动审核、交付和复现 | 成品缺陷、元数据泄露、断点恢复、源码重编译、公开/内部目录隔离测试 |
| 9 | 多工程案例端到端 | 同项目双模式、文字与图片内容事实一致、人工专业审查及整改记录 |
| 10 | 跨 Harness/平台兼容及核心发布 | Windows/macOS/Linux、重点 Harness 实际安装/调用、性能压力、文档及发布包验证 |
| 11（可选） | 独立工程文件适配 | DOCX/PPTX/DXF/MSPDI XML/XER 等按需实现、原生可编辑对象、目标软件打开及跨格式对账 |
| 12（条件性扩展） | 商业封闭工程格式 | MPP/DWG 等按实际需求验证；目标软件/许可证/平台缺失时登记阻塞，不影响核心发布 |
| 13（可选专项） | 开放模型、空间建模及图解 | IFC/STEP 等实际选定格式、场地/建筑模型、坐标与属性、精确几何与网格区分、模型视图渲染、二维三维一致性 |
| 14（可选专项） | BIM 协同及工程模拟 | 多专业聚合、碰撞/净高、量算与清单映射、版本差异、轻量化、4D/5D、施工工序及运输场景；按工程样例验证 |
| 15（条件性扩展） | 商业软件、工业格式与点云适配 | Revit/SketchUp/3ds Max/Navisworks 等按需求选型，其他软件接口和点云分批验证；原生读写与转换能力独立验收、授权与平台限制明确 |

每阶段完成标准：功能真实存在、相关测试通过或明确阻塞、diff 已审查、无无关修改、更新开发状态及文档、原子 commit。禁止删测试、降低断言、吞异常、跳过失败、虚构成功记录。未具备所需模型、许可证、工具、平台或资料时记录限制，继续不受阻塞的部分，不宣称已全面兼容。依赖版本查实际文档后固定，不无关升级。可选能力不得阻塞核心流程，缺能力时应显式报错或使用用户批准的替代方案。

## 21. 测试与最终验收标准

至少建立以下合成或经用户授权脱敏的案例：建筑工程文字标、机电工程图片标、暖通改造（关键设备运输和供冷节点）、严格暗标、施工场地受限、劳动力峰值受限、图纸清单矛盾、扫描招标文件、评分缺失/补遗变更、人员证书过期或缺证、政府手续适用性未知。实际工程案例不可得时先以明确标注的合成数据验证，真实工程验收列待完成，不能虚称实战通过。

| 验收项 | 通过条件 |
|---|---|
| 上游研究 | 所有列出项目均有访问/许可/功能/采用结论；不可核实项明确说明；无盲目复制和未审查依赖 |
| 招标解析 | 对人工标注测试集全部强制及评分项可追踪，无法读取内容明确登记，不遗漏已识别否决项 |
| 证据链 | 所有关键工程数据、评分依据可定位原文；假设、冲突及未知显式标记；不存在悬空引用 |
| 图纸及清单 | 可读取目标格式、量纲及数量对账、图号定位、版本冲突可报告 |
| 施工方案 | 与项目实际工程量、工艺、设备、工作面及约束匹配，专业人员可复核 |
| 平面布置 | 有可编辑几何与源数据、阶段布置、矢量成图、确定性冲突检查；概念图不冒充精确图 |
| 进度计划 | CPM 与基准测试一致、关系和日历口径明确、关键路径与时差可验证、无可行解能解释 |
| 资源 | 工日/人数/峰值与排程对账，限额冲突可检测；两种排版模式使用同一数据 |
| 人员简历 | 真实材料追溯、有效期和岗位校验、无伪造，暗标按要求脱敏 |
| 手续办理 | 属地和项目适用性、官方依据、责任主体、时限及计划依赖明确；未知不假装通过 |
| 文字型 | Typst 直接编译，长篇版式、中文、跨页表格、目录及格式限制通过样例验证 |
| 图片型 | Typst 直接编译，30种有效布局有样例，工程图解与数据正确，文字可检索 |
| 声明式信息图 | 已选后端完成至少12类真实图解、DSL/源数据追踪、SVG 自包含与暗标检查、中文/版面/可检索性实测、最终 PDF 视觉审核；未通过候选不得声称已集成 |
| 模拟评分 | 严格实际分制、硬门槛独立、客观规则可复算、主观证据与区间合理、评分与成品哈希对应 |
| 整改与质量 | 无未解决已识别的 P0/P1；每页有机器和视觉检查记录或显式待审；正式 PDF 无已识别重大缺陷 |
| 安全与合规 | 原始资料不被覆盖、无意外上传、公开和内部文件隔离、无敏感信息进入测试和公开仓库 |
| 兼容性 | 至少验证基础文件+CLI模式，并对可获得的目标 Harness 实际测试，提供兼容矩阵和未验证项 |
| 复现及交付 | 源码、资产、数据、版本和构建步骤可用；测试及 Git 提交可复核 |
| 全量工具选型 | 第 2.7、2.9 节全部候选及第 19.2 节格式完成分类和取舍登记；核心/可选/商业/扩展边界清楚，无未审查强制依赖 |
| 历史样式 | DOCX 与 PPTX 分别具备样式提取、映射及实际渲染对照案例；差异可解释 |
| 多格式协同 | 已实现格式共享同一数据快照，工程数量、计划、资源、人员、手续及图表数据一致；关键差异阻止该文件交付 |
| 可编辑格式 | 已声明支持的操作通过目标软件或兼容验证工具的真实编辑和重新打开测试；MPP/DWG 独立列明许可证、平台、版本、转换损失及未验证能力 |

三维专项（仅对实际启用能力设发布门槛）追加验收：

| 验收项 | 通过条件 |
|---|---|
| 模型格式及适配 | 全量格式调研台账完整；声明的操作有独立样本、目标版本、许可证、实际读写及往返报告；未验证不得标记支持 |
| 模型坐标及几何 | 已知尺寸、单位、楼层、旋转与变换样本对账；精确几何和网格误差分开记录；无法确认的模型禁止用于精确计算 |
| 多专业协同 | 多模型坐标、对象身份及版本可追溯；已知碰撞、允许接触、净高边界和重复构件测试通过 |
| 工程量及属性 | 基准样本可复算，来源、计量规则、单位、对象映射及清单差异清楚；缺失和重复可检出 |
| 版本对比与轻量化 | 预设新增/删除/修改及精度损失可识别，保留原始模型、对象映射和差异报告 |
| 点云（启用时） | 已知坐标、单位、采样和配准误差可验证；不能将不可见区域当作无障碍空间 |
| 4D/5D 及模拟 | 计划、清单、成本与模型版本可对账，未映射及冲突显式报告；安全验算不得由动画替代 |
| 渲染及标书联动 | 同一数据版本驱动二维图与三维图；视图可重建，源模型/概念图清晰标记，技术标逐页审核涵盖三维图解 |
| 商业集成隔离 | 无商业软件、账户、许可证和 GPU 的基础环境仍可执行核心流程；已启用适配器有安装/授权/安全说明及实际验证 |

最小专项样例：合成建筑模型与已知构件量、两专业已知冲突模型、带坐标变换的合并样例、两个已知差异版本、场地布置二维三维对照、计划构件映射与缺失成本样例。商业原生格式、工业模型和点云仅在具备合法样例与授权环境时添加实际测试；不以合成开放格式测试替代原生格式验收。

测试分为 schema/单元测试、算法基准与性质测试、解析回归、编译及视觉 golden samples、集成和必要 E2E 测试。对典型错误主动注入（缺页、循环依赖、资源超限、数量重复、评分封顶错误、字体缺失、身份泄露、图文矛盾）确认能真实发现。评价准确率等量化指标必须明确人工基准、分母、样本及方法。性能记录真实环境、输入页数、模型调用次数、Token、编译时间及内存，不承诺未经实测的节省比例。

## 22. 最终开发交付清单

- TenderBlueprint 主 Skill、参考资料、专项模块、运行脚本、模板、schema 及测试。
- Typst 文字型及图片型完整生产管线，不依赖 PPT Master 或 Office 中间链路。
- 工程平面布置、进度及资源计算、人员简历、政府手续、绘图和评分工具的可运行实现。
- 声明式信息图专项选型报告；已采用时交付本地 CLI 适配、工程语义模板及主题、DSL 与可复现 SVG 示例、质量检查及实测报告；未采用时记录阻塞和替代选型。
- 至少一套同一项目双模式演示 PDF 及可复现源码，另附各专项脱敏示例。
- README（快速开始、依赖、命令、配置）、安装及卸载说明、开发文档、跨 Harness 适配说明、项目状态恢复说明。
- 开源研究台账、ADR、许可证与第三方声明、测试记录、算法及评分局限、尚未实现事项。
- 全量工具调研与选型矩阵、核心/可选/商业/扩展依赖清单、多格式能力和保真测试报告、历史 Office 样式复刻样例。
- 对已实现的可选工程文件格式提供独立适配器、安装及授权说明、真实可编辑样例和跨格式数据对账；对未实现或未验证格式明确限制。
- 三维工具与格式全量候选台账、选型矩阵、操作级兼容矩阵、许可及平台说明；对已实现能力提供可复现模型样例、几何/属性对账、模型关联及渲染测试、适配器诊断与已知损失报告。
- 完整可审查 Git 历史，最终报告列出关键文件、测试、commit hash、未验证环境与风险。不自动 push。

## 23. 最终执行原则

先证明核心工程计算和两种 PDF 排版路径可行，再扩展功能；优先减少模型重复劳动，让招标要求、工程事实、评分证据和专项图表可缓存、局部重算、跨项目复用。不能用生成漂亮 PDF 掩盖施工逻辑错误，也不能用高模拟分掩盖废标风险。完成标准是能实际处理招标资料、产出有依据的专业技术标、发现问题并支持人工复核，而不是拥有最多的技能文件或依赖数量。
