# 从选题到经营复盘

## 谁负责什么

| 环节 | 实现和交接 |
| --- | --- |
| 主编、研究、分析 | `profiles.json` 定义三个栏目。`feeds.py` 获取元数据、标准化、分组去重和比较快照。`operations.recommend` 从两周内未使用的线索中选题，记录理由。规则计算不调用模型 |
| 选题编辑与编剧 | `writer.py` 用两个结构化提示分别决定切入点、产出分镜。模型无工具权限。相同栏目、模型、模板及输入命中缓存时直接使用结果。可在本机配置 `STUDIO_OLLAMA_MODEL`，仅编剧可另设 `STUDIO_WRITER_MODEL`。要用云端先看 [授权与用量](PROVIDERS.md) |
| 审校 | `agents.py` 使用 LangGraph 路由，节点之间以作品 ID 传递。规则检查分镜结构、资料是否齐备、完全重复的旁白和部分不当承诺。运行在待审处结束，编辑复核、改稿或退回。两轮自动改写后转人工。旧页面的版本号不能批准新稿 |
| 制片和质检 | 批准后写分镜和文案。`renderer.py` 输出 MP4、SRT、JPG。完整解码、音轨与字幕检查通过后保存 SHA-256。恢复时检查已审分镜与成片指纹。检查细则见 [制片说明](VISUALS.md) |
| 分发 | 三个平台分别写本地预演。真实上传仅在独立命令显式授权后进行。操作条件、回执和限额见 [平台说明](PLATFORMS.md) |
| 财务与增长 | `ledger.py` 负责 SQLite、预算、费用、版本和事件。`sync_metrics.py` 合并分平台累计值并单独保存每次观测。`analysis_growth.py` 根据已核实发表的作品产生调整建议 |

```mermaid
flowchart LR
 A[选题] --> B[确定角度] --> C[写分镜] --> D[规则检查]
 D --> E{编辑复核}
 E -->|退回| C
 E -->|确认版本| F[制片和质检]
 F --> G[三份预演]
 G -.独立授权.-> H[平台提交与本人核实]
 H --> I[登记收入和观看指标]
 I --> J[复盘可比样本]
 J --> A
```

## 命令行操作

在安装目录运行 PowerShell。示例用 `$id` 保存已创建的作品编号。新稿先复制示例到私有目录，并修改为自己的内容。自拟题材需选用匹配的画面模块，去掉与新故事无关的专用图形。

```powershell
$p = '.\.venv\Scripts\python.exe'
& $p cli.py init
& $p cli.py refresh
& $p cli.py topics --category 体育 --sort published --limit 5
& $p cli.py recommend --category 体育
Copy-Item examples/sports.json data/my-story.json
# 先在编辑器中修改 my-story.json
$job = & $p cli.py save data/my-story.json | ConvertFrom-Json
$id = $job.id
& $p cli.py show --id $id
```

如果要用本地模型，改用 `cli.py draft --url "已入库的原始链接" --angle "角度" --evidence "核实依据" --rights "素材权利说明"` 创建稿件。X、TikTok 和 YouTube 线索也可在网页手工导入。前述 `refresh` 会联网查询公开频道，完全离线时可省略。

确认最新稿件编号、来源和版本后，在网页操作或选用以下命令。每次编辑后重新核对版本。批准将实际制作并本地预演。

```powershell
& $p cli.py save data/my-story.json --id $id --revision 1
& $p cli.py show --id $id
# 本例假设经本人审核通过的是第 2 版
& $p cli.py approve --id $id --revision 2 --reviewed
& $p cli.py preview --id $id --platform YouTube
& $p cli.py list
& $p cli.py advice
```

每个 `data/作品编号/` 保存 `job.json`、`posts.json`、`video.mp4`、`cover.jpg`、`captions.srt`、`render.json`、`preview-平台.json`。有真实业务时还会生成回执、公开核实、指标与历史文件。改版用命令或网页，避免直接修改数据文件。

## 预算、成本和对账

系统按人民币核算。默认每天 20 元、单条 6 元、每天 12,000 Token。栏目预算另见 `profiles.json`。预算用于在模型请求前拦截超额消耗。手工登记的实际支出可以超限，须如实记录。模型 API 估算另列，手工费用请勿重复登记。语音、算力、人工和订阅要自行按实际支出或合理分摊补录。数据完整性由记账者确认。

- `cli.py cost file.json` 接收 `id`、`currency` 及费用项。可用项包括模型调用、视频生成、配音、素材、算力电费、服务器分摊、订阅分摊、平台费用、人工、其他。同一项用本次金额替换，省略的项保留，空值删除。改动费用按本次登记日计入预算。
- `cli.py metrics file.json` 接收 `id`、`platform`，以及累计 `views`、`qualified`、`monetizable`、`impressions`、`completion`、`revenue` 等。完播率用 0 至 100，收入填折算后实际到账人民币，保留对账依据。只填本次取得的值，遗漏的历史值仅沿用展示。可传实际取数时间 `observed_at`，含时区。单件作品每个平台仅对应一个账号的一条视频。
- `cli.py holds` 查看状态未知的请求。先确认请求已经结束并查服务商账单。确定无费用和用量后用 `cli.py reconcile --key KEY --decision release --reference 账单依据编号` 释放。已有用量则用 `--decision charge --inp 输入量 --out 输出量 --amount 实际人民币金额` 并保留其他参数。同一预留只可处理一次。请勿在服务仍执行时释放。
- 净利润 = 已登记到手收入 − 已登记成本。ROI = 净利润 ÷ 成本 × 100%。千次播放成本使用总播放。回本线按当前每次有效播放到手收入折算，向上取整。全公司同一作品只计一次成本。单平台视图在已登记实际指标或核实公开的平台之间均摊。统计按作品创建时间筛选。缺必要值或除数为零时显示未知。
- **仅供验算**。一次制作费 6 元，两个平台各 2,000 次有效播放，每千次 2 元。总收入 8 元，利润 2 元，ROI 33.33%，回本需要 3,000 次有效播放。该算例只在临时测试库运行。

## 调度和回看

工作台运行时每 25 秒检查排期。定时采集按 UTC 小时占一个时段。起稿按栏目时区与日期占一个时段，到点后执行。单次检查领取一个时段，也可用 `cli.py tick`。同一时段失败或中断不会重复领取。已建档的失败任务点击重试，尚未建档的任务到选题页手动启动。错过整天不补发。所有原创都要审核。

本地任务可用 `pause`、`resume` 或 `retry` 加 `--id`。暂停在阶段边界生效，每个失败作品最多手动重试三次。启动时恢复中断的本地任务，云端有疑问的调用暂停。未知平台提交先查看后台和 [对账说明](PLATFORMS.md)，避免重复操作。

核实公开后，按 24、72、168 小时各自前后 10% 的时间窗比较。需同栏目、同平台、同来源、同四小时时段至少三个不同公开视频，且同批登记有效播放、完播率、收入并已有成本。每条在每个窗口只取一个最近观测。分析用当前成本在已核实公开的平台均摊。有效播放中位数至少 100、完播率中位数至少 50%、利润中位数大于零时，同源评分上调 8%。利润中位数为负时下降 5%。多个可比组取调整中位数。样本不足维持原计划。记录推荐理由，下一批在相同窗口复测，不自动改预算或发帖。
