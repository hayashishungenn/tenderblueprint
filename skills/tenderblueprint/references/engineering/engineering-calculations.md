# 工程计算与安全验算（`tenderblueprint calc`）

本册是 168 计算器、403 标准图集、94 节点国标分类与材料库的权威使用手册。参数细节以 `tenderblueprint calc --help` 与 `tenderblueprint calc --list --json` 为准；本册与运行时不一致时以运行时输出为准，并按维护流程修正本册。

## 施工安全书图试算

安装本项目的 `safety-bundle` 可选依赖并准备 Typst。仓库内运行示例：

```powershell
tenderblueprint calc --catalog-id PM01-004 --input examples/safety-parity/PM01-004/input.json --out-bundle out/parity/PM01-004 --json
```

每个目录号使用独立输出目录。只读取 current.json 中 state 为 ready 且输入摘要相符的 run_id，验证 manifest.json 后取 report.pdf、drawings.pdf 和各图 DXF。parameters.json 记录输入字段路径，audit.json 记录未舍入验算值。超限仍出带警示的书图。旧模型保留原有容差，新增分项按原值比较。135 项合成输入见 examples/safety-parity/synthetic.json，均限局部试算，品茗同版实测和工程签审待核。

- PM01-001 输入连接和杆件承载限值。PM01-004 楼板支承用 slab_reaction_limit_kN 替换 foundation_capacity_kPa。
- PM02-025、026、039 设置 continuous 为 true，提供 longitudinal_limit_kNm 和从左侧板柱起算的 extra_posts_m。连续模型仅支持均布作用，不接收 point_loads。分柱的梁底支点为居中一根或跨越中心的两根。
- PM01-004 楼板工况和 PM02 支撑分带可给 support_floor，字段同 PM02-005，去掉 reaction_kN。程序传入控制立杆反力。slab_strip 指定简支板带，lower_floors 从上到下列出下层层高及承载限值，中间层另给分担率与杆数、限值，末层承担剩余增量。邻杆叠加另核。
- PM05-001 可另给 embedment_m 表示最终坑底以下桩长并逐步试算抗隆起。PM05-003 的 boarding 含 direction（horizontal 或 vertical）、bay_m、board_width_m、moment_limit_kNm、end_limit_kN。PM06-003 的 well_points_m 是以基坑左下角为原点的坐标对数组，承压井可加 observation（x_m、y_m、elapsed_time_d、storage_coeff）叠加观测点降深。
- PM05-004 圆弧可用 bishop 或 swedish，后者默认等宽竖条 20 条。slice_layout 可选 uniform 或 boundary。仅支挡结构明确时传 retaining_grade（1、2、3），只搜索输入组合。PM05-007、008 分别用 planar、janbu，后者未修正。多滑面用 surfaces 数组替代单个角度或折线，返回最小值。
- PM05-007 要找均质、干态、仅坡顶均布超载的解析最小值，可用 method=planar_min，去掉 slip_angle_deg，要求黏聚力为正。PM05-008 可用 method=transfer，给坡高、坡率、slip_polyline 和 transfer_terms。按坡顶到坡脚顺序逐段给 resisting_kN_m、driving_kN_m，除末段外每段另给 psi。仅汇总给定力，勿混传 Janbu 的分层和水位参数。
- PM05-001 可传 sidewall_grade（1–3）列出重要性系数。PM05-001、006 可另给 dry_slip，含 dry=true、required_K、slices。每条输入 width_m、weight_kN_m（不含附加荷载）、surcharge_kPa、alpha_deg、friction_deg、cohesion_kPa。该项是独立干态条分复核，主体水位、几何与滑面适用条件须另核。
- PM01-023 可用 deflection_table 选择 DB32/T5173-2025 或 DB42/T2133-2023，另核悬臂 2L/400，保留原筛查。PM01-004 用 bearing_reference 替代 foundation_capacity_kPa，含未折减 fak_kPa 和 category（granular、clay、rock_concrete）。模板支撑分带用同名对象替代 soil_capacity_kPa，类别为 natural_granular、fill_granular、natural_fine、fill_fine、rock_concrete。不可与楼板支承混用。
- PM02-025、026、039 用 open_frame_wind 查纵向单排敞开架风压。给 type（B 或 Z）、fully_braced、w0_kPa、mu_z。满布竖向斜杆时还需 diagonal_mm（B 型 38，Z 型 48.3）。不含风荷载组合。PM02-002、003 的 vertical_load_table 限杆件直接传力、含支架自重的均布线荷载。给 direct=true、includes_self_weight=true、tube_mm=48、wall_mm=3.5、pitch_m（纵横等距）、load_width_m（分担宽度）。跨空另给 truss_height_m。表外值拒绝。
- PM01-004 自动判级仅供核对。PM02-025、026、039 可配对设置 top_step_m 与 jack_overhang_m。PM02-038 可传 post_grade（Q235 或 Q345）。PM02-030、041 可另传 frame_width_m、frame_clear_m、frame_span_m 核门架列距与跨距，梁模限平行梁跨。
- PM12-001 单列骨料温度对应系数。PM12-003 可传 transport（mixer、open_large、open_small、closed、cart），两项温度仍为近似值。PM12-013 可用 layers 数组替代 u_W_m2K，每层填 thickness_m 和 conductivity_W_mK。手册取值的项目适用性及同版结果均待核。
- extended.json 列出新增 152 项输入。PM11-001 至 005、PM14 全部、PM15-001 和 020 仅本地登记，读取 record.json，无计算书或图纸。其余按模型范围出试算书图。PM15 平面刚架节点约束依次为 x、y、转角，节点力用 kN，力矩用 kN·m，均布作用沿局部 y 轴，section_ratio 从杆件起点量起。各专用工况、材料设计与实际对照仍待核。

- PM01 拉结挑梁可选 elastic_tie（转角合成除外），输入梁 EI_kNm2、拉杆 EA_kN、挑端 deflection_limit_mm 和后锚 anchor_limit_kN。PM05-005 分步路径在各 stage_depths_m 按滑面角 slip_angle_deg 截取 rows 的有效锚固段。PM16-002 至 011 可用 zones 数组指定各区 name、x_m、y_m 和条带 input，分区边界共杆另核。仓外变参示例见 scripts/safety_parity/accept_expansion.py。

## 1. 入口与输出

```bash
tenderblueprint calc --list [--discipline <专业>] [--json]          # 列出计算器（168 个，可按专业筛选）
tenderblueprint calc --id <calc_id> --input <参数JSON> [--json]     # 单项计算，参数文件为 JSON 对象
tenderblueprint calc --batch <批量JSON> [--out-json <文件>]          # 批量计算，文件为 [{calc_id, params}]，单项失败以 error 行回收不中断整批
tenderblueprint calc --id <calc_id> --input <参数JSON> --out-json <文件> --out-md <文件> --out-typ <文件> --out-svg <文件>
tenderblueprint calc --sections [--family <型钢族>] [--spec <规格>]  # 型钢截面库查询（74 种）
tenderblueprint calc --taxonomy [--discipline <专业>] [--hazardous]  # 国标分类树（94 节点），--hazardous 只看危大节点
tenderblueprint calc --standards [--standard-query <关键词>] [--standard-kind <类型>] [--mandatory] [--id <calc_id>]  # 403 条全集目录检索
```

- 计算结果统一为结构化信封（`calc_id`、`ok`、`checks` 逐项判定、`errors`/`warnings`）；`--json` 时 stdout 为 JSON。参数缺失、材料不存在、数值非法以 `code` 归类报错（未知计算器、参数结构错误、材料/数值错误），不静默填默认值。
- 导出：`--out-json` 写结果 JSON，`--out-md` 写 Markdown 计算书，`--out-typ` 写 Typst 计算书片段，`--out-svg` 写计算简图 SVG；均为 UTF-8。SVG 简图只表达计算模型与几何关系，不替代施工图；无尺寸依据时标注示意/待核。
- 危大判定：`safety.hazardous_classifier` 按类别与参数判定是否属于危大/超危大工程，输出判定依据与是否需专家论证；判定只回答「是否触发门槛」，方案编制与论证仍须人工完成。

## 2. 17 专业 168 计算器分组速查

| 专业（discipline） | 数量 | 代表能力 |
|---|---|---|
| `safety`（施工安全/品茗·广联达安全核心） | 71 | 脚手架（扣件/盘扣/碗扣/门式/附着升降/悬挑/吊篮/卸料平台）、模板（梁/柱/墙/回顶/贝雷梁）、基坑（土压力/降排水/放坡/排桩/土钉墙/挡墙/抗突涌）、基坑集成（`pit_integration`：契约校核/方案筛选/索引追溯，S86/S93/S94）、基坑围护与支撑（`pit_support`：截面/嵌固/锚索/钢撑/混凝土撑/角撑/格构柱/装拆/双排咬合，S87–S88）、基坑地层与边坡（`pit_ground`：分层侧压/平面折线圆弧滑动/隆起/重力墙/水泥土墙/土钉锚杆/挖孔桩/变形接口，S89–S90）、基坑降排水（`pit_water`：集水明排/集水井/帷幕渗流/大井/井点/减压/突涌/沉降/回灌/Theis/管涌，S91–S92）、塔吊与升降机基础及附着、起重吊装、临水临电、防护棚、围墙抗风、泵送、爆破安全距离、危大/超危大判定器、大体积与冬期混凝土温控 |
| `structural`（结构） | 43 | 钢结构（构件/牛腿/钢梁稳定/板件等级/节点域/柱脚/网架球节点/门式刚架）、混凝土（梁受弯受剪/偏心柱/裂缝挠度/冲切/双向板）、砌体、地基基础、抗震底部剪力法、核心筒与剪力墙（轴压比/边缘构件/连梁/高宽比与位移角）、荷载组合与高层风荷载、钢管混凝土/SRC/组合梁栓钉、预应力、群桩沉降、隔震支座、CFRP 加固、YJK/PKPM/TSSD 对照口径（`structural_tssd`：锚固搭接/代换/双向板/过梁雨篷/楼梯斜板/高强螺栓/檩条）、22G101 平法钢筋算量 7 项（柱/梁/板/剪力墙/基础/楼梯/定尺下料） |
| `hvac`（暖通空调） | 9 | 风管水力、空调水力与水泵、冷负荷与送风量、防结露保温、风管严密性、湿空气状态、防排烟风量、散热器与地暖、洁净室换气与正压 |
| `plumbing`（给排水） | 8 | 建筑给水、重力排水、消防给水、管道水压试验、室外雨水与管渠、屋面雨水、化粪池与隔油池、生活热水耗热量 |
| `electrical`（电气） | 7 | 临时用电负荷、电缆截面三控、接地电阻、照明照度、桥架填充率、年预计雷击与防雷类别、无功补偿与短路校验 |
| `power`（动力/工业管道） | 5 | 蒸汽管道热膨胀、压缩空气管道、管道支吊架跨距、工业压力管道壁厚与水压、燃气管道压降与流速 |
| `architectural`（建筑） | 4 | 楼梯几何与净空、疏散与窗地比、围护传热与热惰性、混响时间与隔声量 |
| `automation`（自控） | 4 | 调节阀 Cv、4-20mA 回路、UPS 与蓄电池、DDC I/O 裕量 |
| `municipal`（市政） | 4 | 埋地管道覆土与环刚度、顶管顶力与后背墙、道路轴载与基层、海绵城市调蓄容积 |
| `fire`（消防） | 3 | 自动喷水作用面积流量与末端试水、灭火器配置、气体灭火用量与泄压口 |
| `curtainwall`（幕墙） | 2 | 玻璃幕墙强度挠度与硅酮结构胶宽、立柱横梁与预埋件锚筋 |
| `energy`（新能源） | 2 | 屋面光伏支架荷载与风吸抗拔、充电桩负荷与变压器扩容 |
| `prefab`（装配式） | 2 | 预制构件脱模吸附与吊索、预制墙板斜支撑与叠合板挠度 |
| `civil_defense`（人防） | 1 | 战时通风量与过滤吸收器 |
| `industrial`（工业） | 1 | 动力机器基础质量比与避振 |
| `inspection`（检测） | 1 | 回弹法混凝土强度推定 |
| `mep`（机电抗震） | 1 | 机电抗震支吊架地震作用与锚栓校核 |

完整清单以 `calc --list` 为准（按 `calc_id` 排序，含标题、必填参数、标准依据 `standard_refs` 与国标分类 `gb_codes`）。新增计算器必须先在注册表登记 `discipline`/`gb_codes`/`standard_refs`/`title`/`required_params`，再补测试金标准，不得只加手册说明。

## 3. 材料库（74 型钢 + 6 类材料）

- **型钢截面库**（74 种）：`calc --sections` 按型钢族（`--family`）与规格（`--spec`）查询，返回截面几何与力学特性；计算器以 `section_spec` 参数引用，规格不存在时显式报错，不近似代用其他截面。数据文件 `steel_sections.json`（随 wheel 打包）。
- **施工材料库**（6 类）：钢材牌号、混凝土强度等级、木材/胶合板、拉结螺栓、钢丝绳、电缆额定载流量，仅作计算取值的权威来源台账（数据文件 `construction_materials.json`，随 wheel 打包）。电缆载流量为常用工程近似值，正式设计须以厂家样本与现行规范复核；其余牌号/等级参数须与项目材料清单一致后使用。

## 4. 标准图集与国标分类联查

- `calc --standards` 检索 403 条全集目录（含 38 本 `GB 55001–GB 55038` 全文强制通用规范），支持关键词/类型/规范号精确/仅强制筛选，加 `--id <calc_id>` 按计算器反查适用标准；目录口径与选用判定见 `references/engineering/standards-index.md` 第 14 节。
- `calc --taxonomy` 输出 94 节点国标分类树，可按专业筛选、加 `--hazardous` 只看危大节点；计算器注册表以 `taxonomy` 节点码（`gb_codes`）挂靠，目录条目亦带 `taxonomy_codes`，三者口径一致。旧 42 单元映射见 `references/authoring/reference-library.md`（`map_legacy_unit_to_gb`）。
- 标准条文数值不得凭目录摘要写入正文：目录命中只证明标准存在与类型，条文定位、现行效力与数值仍须按 `standards-index.md` 核实流程关闭待核项。

## 5. 边界声明（筛查模型）

- 本组计算器为**工程筛查与方案阶段校核模型**：按注册表登记的标准依据与公式做确定性复算，输出逐项 `checks` 判定与裕度，不替代注册结构工程师签章、专项方案专家论证、第三方检测结论或施工图审查。
- 输入参数须来自项目事实（图纸/清单/岩土/实测），手册示例数字与材料库默认值不得直接当作项目参数；参数缺失时报告缺口，不填经验值。
- 规范版本、条文效力与适用范围未核实者，计算书中对应依据标待核，正文不得写为已核实结论（见 `standards-index.md` 第 5、13 节）。
- SVG 简图为计算模型示意（几何关系/受力简图），无比例或尺寸待核时必须在图注中明示，不得冒充施工详图。
- 基坑待核语义保留意见：`pit_ground_cement_soil_wall` 宽度比待核时 `passed=True` 仅代表强度筛查项通过；调用方（含 `pit_integration_sieving`）须显式检查 `width_ratio_pending`，不得以 `passed` 推断宽度比通过，待核时标待核淘汰或降级。
- passed 语义全挂声明：passed 仅代表已给校核项通过；凡 `pending_items`/`width_ratio_pending`/`contract_ready=false`/`lock_pending` 等机读待核标志非空，S93 筛选与端到端不得以 passed 推断整项通过，须显式检查并标待核淘汰或降级。
- S93 实调绑定（`pit_integration_sieving`）：逐工况须绑定已核 S86 契约（`contract_params` 实调通过且覆盖全部 `required_stages`）与真实 `params` 复算，`results`/`checks` 完整信封须与实调逐键一致（NaN/Inf、bool 与数值混淆、额外键均判不一致）；仅 WD-01 基坑计算可充当设计证据，编排类 contract/sieving/index 三项与非基坑专业一律淘汰；缺契约、错工况、错专业、重复 ID、待核标志、签名不一致均淘汰或待核，旧 `{calc_id, passed}` 自报仅记未验证记录。合同结果（`contract_result`）若与实调不一致同样降级待核。深度与覆盖另见下条。
- S93 深度与覆盖（A+B）：params 中可识别开挖深度字段（`excavation_depth_m`/`slope_height_m`）须与契约工况 `excavation_depth_m` 一致（1e-6 容差），错深度淘汰；`support_level_depth_m` 为支撑层标高（小于开挖深度）语义不同，不参与等值比对；同方案内 `(calc_id, params)` 签名跨工况逐字重复即待核淘汰并列 `duplicate_call_groups`；覆盖按逐工况受力状态判定（none 无支撑要求、strut 须 support 族、cast 回筑须 support 装拆或 ground 永久结构且边坡单项不算、dewatered 或水位在坑深以上须 water 族；dry 仅当水位深于坑深才豁免，dry+浅水位矛盾待核/须 water，未知状态拼错/未声明待核；水位超过土层总厚为不可用形状，契约覆盖失败，不得以其不可行冒充水门通过），不得以全方案并集错位通过，单一调用无法同时满足同工况多族时显式待核或追加多项（`stage_calls` 可为列表）；feasible 行以 `stage_families` 逐工况与 `scope` 外显（仅一种族不得标 multi_family），单项仅标单项校核；feasible 含义以代码 assumptions 四条（实调绑定/深度绑定/重复签名/覆盖门）为准，不得读作单项校核完整性断言。
- 基坑专项缺口逐项保留：弹性地基梁内力求解、三维渗流、降水耦合沉降、群井叠加、部分穿透、定水头/定流量边界修正、圆弧浅层漏检专项例、隆起分母分层复核、条文逐条核原文；均标未实现/待核/需专项，禁止自动判定安全或正式签认。
