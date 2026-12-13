# S37–S41 本机批处理交接

[执行任务书](requirements/2026-12-13-full-ocr-taskbook.md)。书籍 OCR 与专业试稿独立进行，草稿使用已有文字资料。真实输出仅在 %LOCALAPPDATA% 下的 TenderBlueprint 工作目录。

## 查看和暂停

在仓库根目录运行 PowerShell 7。status.json 的 counts.review 是待审，isolated 是隔离，failed 是请求或解析失败。processed 包含以上三项，另有 active 与 remaining。以 updated 的时间戳及实际进程共同判断运行状态。

~~~powershell
$work = "$env:LOCALAPPDATA/TenderBlueprint/book-workspace/s38"
Get-Content "$work/status.json" -Raw -Encoding utf8 | ConvertFrom-Json | Select-Object state,processed,counts,remaining,updated
New-Item "$work/PAUSE" -ItemType File
~~~

最后一行仅在需要暂停时运行。当前页提交后检查暂停标志。确认恢复时将 PAUSE 改名为未使用的历史标记。程序无开机自启，电脑休眠、应用退出或服务异常后检查进程，再按下例恢复。锁只允许一个写入进程。需要 Windows、本地 Ollama、pypdfium2、Pillow、psutil。已有本机环境使用以下命令，不重新同步依赖。

~~~powershell
$env:PYTHONPATH = "$PWD/src"
$env:PYTHONUTF8 = 1
.\.venv\Scripts\python.exe -B scripts/book_batch.py --limit 0 --retry-failed
~~~

默认仅处理总计 20 页，0 表示整个队列。成功记录和隔离页均跳过。失败记录先保留在 attempts 再重试。中断时未提交页会重新识别。输入清册或模型变化时停止，当前版本需另建独立批次，尚未实现跨批次按变化项自动复用。服务异常采用整队暂停。不同分栏的重试坐标仅为候选，尚未自动二次识别。原始返回在 queue.sqlite 内，按页存储。统计未包含人工准确率或正式审核。同步盘扫描件不在书籍队列内。

## 专业组稿

沿用 [私有草稿说明](private-drafts.md) 的环境。运行以下示例，批次名需新建。组别可用 civil、mep、decor、manage、other，分别读取私有目录 s40 下同名 JSON。字段 steps、checks、exceptions、figure 用于图册，图名仅作待补提示。

~~~powershell
$root = "$env:LOCALAPPDATA/TenderBlueprint/distill-six"
.\.venv\Scripts\python.exe scripts/private_drafts.py $root 新土建样稿 --group civil
~~~

本轮五组共 31 张新卡、48 处来源、124 个待核项目字段，15 份 PDF 共 119 页。核对标题、正文及来源标识隔离。模拟工期从 30 改为 36 日历天后，三类 PDF 同步更新。连同原有 11 张共 42 类候选，未晋级审核库。实际图纸、现行依据、正式入库、逐页视觉签认和 OCR 独立留验仍待完成。
