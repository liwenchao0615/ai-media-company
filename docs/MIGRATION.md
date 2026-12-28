# 从 AI-Media-Studio 迁移到新版

`migrate.py` 把旧版文件快照导入一份独立的新库。源目录只读，默认仅检查。迁移不调用模型，不访问社交平台，也不启用定时生产。

## 一次迁移

先按项目说明装好新版依赖。暂停新旧两个服务，保留旧目录及其备份。在新版项目目录打开 PowerShell，激活新版 Python 环境。下例假设旧项目与新项目并排存放。把 `$old` 指向自己的旧版项目或其 `data` 子目录。

```powershell
$old = (Resolve-Path ..\AI-Media-Studio\data).Path
$previousData = $env:STUDIO_DATA
$env:STUDIO_DATA = Join-Path (Get-Location) "data-import"
python migrate.py --source "$old" --verify-media
```

看到 `"mode": "dry-run"` 后，核对作品数、版本数、选题数、用量、费用、回执和待核查提交数。目标目录在此步不会创建。带 `--verify-media` 时，程序逐条解码成片，并检查封面、旁白、时长和字幕。老片缺少配套文件或编码不同会导致检查失败。若只需保留存档，可省略该选项，之后再人工复查。

确认无误后在同一窗口执行以下命令。**请在写入完成后再启动新版或运行新版 CLI**，否则应用会先初始化空数据库，迁移程序会拒绝覆盖。

```powershell
python migrate.py --source "$old" --verify-media --apply
if ($LASTEXITCODE -eq 0) {
    python cli.py status
    python cli.py list
    python studio.py --open
}
```

启动后核对一条旧片、一个有初稿的作品和各项账目。新目录中的 `migration-report.json` 记录导入计数。再次打开终端时，请先把 `STUDIO_DATA` 指向上次的导入目录。可用 `--target` 覆盖迁移目的地，但该选项不会替后续启动设置环境变量。两者均未指定时，使用新版项目下的 `data`。

目标应是全新本机目录，允许尚未创建或完全为空。含隐藏文件、已有新库、路径重叠或目录重定向的目标均会被拒绝。程序会在目标的同级临时目录准备完整数据并检查 SQLite 完整性。准备成功后才安装到目标路径。如果目标先前为空，其目录本身会由准备好的新目录替换。需要自定义访问权限时，请在安装后核对。

## 数据如何对应

| 旧版内容 | 新版位置和处理方式 |
| --- | --- |
| 作品、初稿、发布时间和选题信息 | SQLite 的 `works` 与 `versions` 以及每条作品的 `job.json`。保留原编号和初稿。没有创建时间时以旧 `job.json` 修改时间补齐。 |
| 成片、封面、字幕、渲染说明和文案 | 复制到同编号目录。已存在的非空成片进入 `ready`，无成片的稿件进入 `review`。只有显式通过 `--verify-media` 的片子才有新版验证结果。原审批状态不会转移。 |
| 平台指标与历史、预演、回执、待确认标记 | 保留旧 JSON 和 `.pending-平台名` 文件。回执或待确认标记仍用于防止重复提交。旧版没有新版账号和文件摘要去重记录，复制到另一编号前应核对平台后台。 |
| `topics.json` | 保留选题快照。已知的旧版 X 关键词样本将曝光计数归到 `impressions`，播放量改为未知。旧速度及旧评分保存在 `legacy_speed` 和 `legacy_score`，等待刷新再评分。 |
| `cost.json` | 逐项写入 `expenses`。旧版没有逐笔记账时间，按作品创建日归集。未登记项仍未知，手动录入的 0 会保留。报告里的 `cost_cny` 仅合计已登记项目。 |
| `usage.json` 与 `activity.json` | 逐条转到 `usage` 和 `events`，保留历史 Token 及事件顺序。已删除作品的用量仍计入总数并列入 `orphan_usage`。记账日按 `STUDIO_TZ` 计算，默认使用上海时区。 |
| 预算、自动化与私密配置 | 保留原日预算、单条预算及 Token 上限。定时采集、起稿和制作都先关闭。旧缓存、模型、凭据、环境配置、排程票据和未列入清单的附加文件不复制。 |

程序仅识别原有分类及标准文件。遇到非法编号、Windows 保留名、重解析点、被导入文件有多个硬链接、单个 JSON 超过 64 MiB、非法金额或格式不匹配时会停止。先在**旧库副本**上排查异常，再选一个新的空目录重试。请勿直接修改唯一的旧数据。迁移结果只确认数据导入情况，公开发布仍需另行核对成片、授权和平台状态。

## 回滚与复测

停止新版进程，保留导入目录供比对。在同一 PowerShell 会话中恢复原先的数据路径，再按原方式启动之前的服务。

```powershell
$env:STUDIO_DATA = $previousData
```

如果此前使用旧版，直接从其原目录启动旧版即可。迁移后新增的作品、回执和账目只存在于新版，切回之前请先单独保存并核对这些增量。脚本不会把新版反向写回旧版，也不会合并两个已有数据库。

在新版项目根目录运行隔离测试无需真实账户。

```powershell
python -m unittest discover -s tests -p test_migrate.py -v
```
