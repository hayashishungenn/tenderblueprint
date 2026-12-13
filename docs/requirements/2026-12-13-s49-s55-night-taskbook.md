# S49–S55 夜间书籍 OCR 续跑与技术标实编验收任务书

2026-12-13 晚间执行。基线 0aacfce。收到用户明确的开跑指令后才恢复 OCR。执行到次日上午仍有剩余时保留断点，报告实际进度。用户未指定截止时间时允许继续至首轮完成或触发停机条件。

## 今晚如何安排

主代理负责 S49 和唯一的 S50 写入进程。并行安排独立子代理开发 S51 隔离页工具、S52 质量评测、S53 私有卡片、S54 实编验收。每人独占文件和测试，禁止再派生。S55 由独立审查代理复核，主代理统一验收。先确认首轮稳定，再启动开发测试。内存紧张时暂停重型编译和全量回归，优先保证 OCR。夜间允许完成首轮及合成测试，真实二次识别须满足 S51，人工验收项留待白天。

### S49 开跑前核对

交接时四根 42 册、18,822 页，5,071 页原生文字、14 页图版、1 页空白，13,736 页进入 OCR，含 16 页独立留验。已核对清册物理页映射、SQLite 记录摘要和状态。暂停时已提交 6,854 页，其中 5,591 页待审、1,263 页隔离、0 页失败，余 6,882 页。旧双路进程已退出，PAUSE 已创建。开跑时重新读取，禁止按这里的数字覆盖现场。

在仓库根目录用 PowerShell 7 执行。检查旧进程、锁占用、可用内存和磁盘，查询本机 Ollama 模型列表即可，预检不发识别请求。核对 queue.sqlite 的 meta、pages、每条 checksum、清册映射与原件摘要。若与状态文件有差异，先依据提交记录查明原因。worker.lock 文件可常驻，禁止删除抢锁。

~~~powershell
Set-Location D:\tenderblueprint
$w = "$env:LOCALAPPDATA\TenderBlueprint\book-workspace\s38"
$env:PYTHONPATH = "$PWD\src"
$env:PYTHONUTF8 = '1'
$py = '.\.venv\Scripts\python.exe'
Get-Content "$w\status.json" -Raw -Encoding utf8 | ConvertFrom-Json |
    Select-Object state,total,processed,counts,active,remaining,updated
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like 'python*' -and $_.CommandLine -match 'book_batch|dual_resume|dual_batch|quiet_s38|dual_s38'
} | Select-Object ProcessId,ParentProcessId
& $py -B -c "import psutil,shutil,sys; print('RAM GiB',psutil.virtual_memory().available/2**30,'disk GiB',shutil.disk_usage(sys.argv[1]).free/2**30)" $w
& $py -B -c "import sys;sys.path.insert(0,'scripts');import book_batch as b;print('model available',bool(b.digest()))"
~~~

### S50 首轮断点续跑

默认用仓库 scripts/book_batch.py 单路续跑。旧私有 dual_batch.py 仍沿用旧分栏判断，dual_resume.py 会在资源恢复后自动重启。今晚不并开这两个入口。需要双路提速时先把最新清册校验、分栏规则和停止行为移植到受测入口，再做独立基准，禁止直接替换现有队列配置。

通过预检且收到开跑指令后，在同一终端执行。建议可用内存超过 5 GiB、工作盘余量超过 7 GiB。现有失败数为零，首轮无需 --retry-failed。--limit 是累计页数，0 表示跑完剩余；默认 20 会在当前断点直接退出。

~~~powershell
if (Test-Path "$w\PAUSE") {
    Rename-Item -LiteralPath "$w\PAUSE" -NewName ("PAUSE-" + (Get-Date -Format yyyyMMdd-HHmmss-fff)) -ErrorAction Stop
}
& $py -B scripts/book_batch.py --limit 0
~~~

前台保持终端运行，电脑接电并避免休眠。由代理执行时使用隐藏进程，日志仅存本机私有目录，记录 PID。启动后确认新增至少 5 条提交，再按每 100 页记录吞吐、隔离率与预计剩余时长。用最近实际提交速度估算，禁止按双路旧速度承诺完工时间。

另开终端暂停时运行以下命令。等待在途页提交、进程退出后核对数据库。

~~~powershell
$w = "$env:LOCALAPPDATA\TenderBlueprint\book-workspace\s38"
if (!(Test-Path "$w\PAUSE")) { New-Item "$w\PAUSE" -ItemType File }
~~~

低于 3 GiB 可用内存或 5 GiB 磁盘、原件或模型变化、服务错误、锁冲突、摘要不符均停止并记录。脚本对单根连续三次失败、内存错误或一般 HTTP 5xx 停机，重复生成上限单页隔离。10 分钟无新增提交时检查活跃页与服务，禁止盲目启动第二进程。失败页排查后再用 --limit 0 --retry-failed 重试一次，保留 attempts。隔离页另走 S51。以数据库和状态联合验收，finished_with_failures 单列失败。

### S51 隔离页重识别

新增 scripts/book_regions.py 与 tests/test_book_regions.py，先实现只读清点、分区预览和独立结果库。旧隔离记录从原始页类别、尺寸和旋转信息重算坐标，双栏按左右阅读顺序分别处理，通栏标题和跨栏表格单独分区。覆盖旧坐标、异常旋转、重复边界、空文本、表格截断及缺图例。保留原始返回与每次尝试，严禁覆盖 s38。

首轮写入结束后才允许真实分区试跑。排除留验页，按根和问题类型分层取最多 40 页，每页最多两轮。对照原图统计修复、新增错误、未改善及待核数。无独立对照或出现关键数值、单位、否定词新增错误时保持隔离，停止扩批。通过人工复核后再批量推广。今晚优先交付可复跑工具和试验清单。

### S52 留验与质量

新增 scripts/book_quality.py 与 tests/test_book_quality.py。冻结模型摘要、提示、渲染参数与评测版本。16 页留验只供独立评测，禁止据此调参或制卡。沿用 S32，正文 CER ≤ 2%，图号图注配对与表格单元格正确率各 ≥ 95%。分别报告分子、分母及未覆盖类型。缺人工对照稿时生成人工转录模板，标记 pending，禁止用模型自评替代。数值、单位、适用范围和否定词逐项核实。

### S53 书籍方法卡与私有方案

独占新增 distill/book_pilot.py 和对应测试。按房建、改造、机电、防水各选一个有证据的工序，从已核原生文本或通过复核的非留验页制卡。每张记录来源摘要、物理页、图表定位、工序、检查、异常、图名、适用条件和待核项。证据不足只生成内部草稿。核查历史 42 类候选的重叠与空缺，逐项报告新增、修订或暂缓。验证撤销来源后正文与图表同步失效。禁止自动晋级或写入正式库。

### S54 技术标实编与导出反例

独占新增 scripts/e2e/s54_trial.py 和对应测试。选择一份已授权且有文字层的独立招标样本，在私有工作区完成要求拆解、标准核查、选材、A4 正文、16:9 图册与检查图册。原始资料不可用时改跑合成案例并注明真实验证待办。实测材料并用与任选、禁止工法、补遗 10→6 后篡改为 9、标准失效、撤销图源、摘要变化、草稿误导出和编译失败恢复。逐项对照正文与图表实际内容，记录页码和阻断原因。只生成内部草稿。

### S55 次晨验收与交接

1. 按四根、逐册核对待审、隔离、失败、未处理、在途的互斥合计为 13,736。16 页留验是子集。列出本晚新增提交量、存量状态变化、异常和下一次恢复命令。首轮跑完与人工审核通过分列。
2. 交付隔离原因表、分区试验清单、留验质量表、卡片来源表及三类试稿。真实输出仅放本机 TenderBlueprint 私有工作区，仓内只留合成测试、代码及脱敏记录。
3. 先跑各模块反例，再跑全量回归。测试进程使用独立空配置并排除 real_ocr，避免测试启动第二个识别任务。独立复审重点查重复页、旧坐标、留验泄漏、来源失效和正式导出。更新开发状态及未通过项。
4. 扫描招标补遗、评分表、人员证书和商务资料继续冻结。禁止外发真实资料、自动审批或正式投标。夜间无法核实的项目列明原因、保留现场。
