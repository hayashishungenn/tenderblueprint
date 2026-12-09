# 第三方许可证与合规清单

- 更新日期：2026-12-09
- 范围：本项目声明的运行/开发依赖、PoC 使用的工具、排版字体，以及研究阶段接触但未复制的上游项目。
- 原则：只记录事实与分发义务，不构成法律意见；对外分发前需重新核对官方许可证原文。

## 1. 直接依赖（pyproject.toml）

| 组件 | 版本 | 许可证 | 用途 | 分发注意 |
|---|---|---|---|---|
| Python | 3.14.3 | PSF License | 运行时 | 允许分发，保留许可 |
| jsonschema | 4.26.0 | MIT | Schema 校验 | 保留版权与许可声明 |
| referencing / rpds-py | 0.37.0 / 2026.9.1 | MIT | jsonschema 依赖 | 同上 |
| pytest / pytest-cov | 9.2.0 / 7.1.0 | MIT | 开发测试 | 仅开发依赖 |
| Shapely | 2.2.0 | BSD-3-Clause | `geometry` 可选依赖 | 保留版权、许可与免责声明 |
| pypdf | 7.3.1 | BSD-3-Clause | PDF 文本层/结构检查 | 同上 |
| python-docx | 1.2.0 | MIT | DOCX 基础读取（extra: ingest/dev） | 保留版权与许可声明 |
| python-pptx | 1.0.2 | MIT | PPTX 基础读取（extra: ingest/dev） | 同上 |
| openpyxl | 3.1.5 | MIT | XLSX 基础读取（extra: ingest/dev） | 同上 |
| ezdxf | 1.4.5 | MIT | DXF 基础读取（extra: ingest/dev） | 同上 |
| Pillow | 13.0.0 | HPND | python-pptx 依赖（图片处理） | 保留许可声明 |
| XlsxWriter | 3.3.5 | BSD-2-Clause | openpyxl 可选依赖（当前随环境安装） | 同上 |
| typing-extensions | 4.16.0 | PSF-2.0 | 解析库依赖 | 同上 |
| Typst CLI | 0.15.1 | Apache-2.0 | PDF 编译（外部程序） | 分发安装包时附 NOTICE/许可；不修改 Typst 源码 |

## 2. PoC 开发机使用、未声明的组件

| 组件 | 版本 | 许可证 | 说明 |
|---|---|---|---|
| PyMuPDF | 2.2 | AGPL-3.0（另有商业许可） | 仅本机验证脚本使用；不上传、不作为默认依赖。AGPL 对网络服务/分发有传染性义务，分发前必须替换或取得商业许可 |
| @antv/infographic | 0.2.20 | MIT | 仅 Phase 0 候选验证；不在 pyproject 依赖中，不作为默认后端 |
| Tesseract OCR | 5.5.3（本机） | Apache-2.0 | 可选 OCR 外部程序；不随项目分发 |
| Poppler pdftoppm | 26.10.0（本机） | GPL-2.0 | 可选 PDF 渲染外部程序；分发/再封装需评估 GPL 义务 |
| Alibaba PuHuiTi（远程 CSS） | — | 字体许可需单独核实 | 原始 SSR 会注入 AntV CDN 字体样式表；PoC 未采用，改用本地 SimSun/Source Han |
| pymupdf-layout | 2.2 | 上游报告为 PolyForm Noncommercial（需复核） | 由 PyMuPDF 2.x 引入；禁止用于商业分发场景，建议固定 PyMuPDF < 2 或改用 pypdf |
| pymupdf4llm | 2.2 | 随 PyMuPDF 生态（需复核） | 同上 |

`examples/poc/verify_pdf.py` 依赖 PyMuPDF；它不是核心运行链路。默认安装（`uv sync --extra pdf`）只安装 pypdf。

## 3. 字体

| 字体 | 来源/许可 | 本项目处理 |
|---|---|---|
| Source Han Sans / Source Han Serif | Adobe，SIL Open Font License 1.1（需以字体随附许可为准） | 优先用于可公开分发的 PDF |
| SimSun / SimHei / Microsoft YaHei | Microsoft/商业字体 | 仅本机 PoC 使用；公开分发前核查嵌入许可，缺字体时显式报告，不静默替换 |
| FangSong / KaiTi 等 | 商业字体 | 同上 |

PoC 的 `document.pdf` 嵌入了 SimSun 子集，`visual.pdf` 嵌入 Source Han Sans 子集。正式项目应按招标要求与企业授权决定字体，并在构建记录中登记。

## 4. 研究参考、未复制代码

以下项目仅用于阅读流程、测试思路或接口设计，仓库中不包含其代码/模板：

- AGPL-3.0：tender-eval-ai/tender-evaluation-assistant、Kentucky-ai/opentakeoff、guangshu100/BidMaster-Pro、FB208/OpenBidKit_Yibiao（AGPL）。
- LGPL-3.0：CeTZ、OpenAEC-Foundation/open-planner-studio、polylux 等。
- 无许可证或未识别：Gakusyun/typst-author-chinese、apcamargo/typst-skills、podcctv/Tender-skills、anlaiye/ark-ai-bid-agent 等；不复制。
- 许可证冲突/限制：Get00/BiaoShu-SKILL（Apache-2.0 与 MIT 声明冲突）、haoyue-dangkong/bid-workflow-skill2（个人非商业许可）。

完整清单与逐仓库结论见 `docs/research/upstream-inventory.json` 和 `docs/research/assessments.json`。

## 5. 输出物合规要求

1. 正式 PDF 中的字体、图片、图纸摘录、企业证照必须有授权或属于投标人自有资料。
2. 不使用来源不明的网络图片、未授权企业 Logo、真实项目照片。
3. 引用规范条文时核对现行版本与官方来源；不把上游 README 中的政策描述当作现行法规。
4. 内部分析文件与正式交付目录分离；人员隐私与证书编号按暗标要求脱敏。
