# 平台接入与验收

以下命令均在项目根目录执行。三份脚本读取 `STUDIO_DATA` 指定的数据目录，未配置时使用项目下的 `data`。导入模块不会创建目录。网络请求的范围由执行的命令决定。

| 操作 | 默认行为 | 本版验证情况 |
|---|---|---|
| `python feeds.py` | 仅读取配置中的公开 YouTube 频道 | 六个频道已实际读取 |
| `python feeds.py --offline` | 只读缓存，不改变采集时间 | 已测试断网与保留快照 |
| X 和 TikTok 授权查询 | 单独指定平台与分类，并提供有效令牌 | 离线测试，未连接真实账号 |
| `python publish.py ...` | 本地预演，无网络请求 | 三平台模拟验收，未实际上传或发帖 |
| `python sync_metrics.py ...` | 核对作品和参数，不写指标 | 模拟授权、超时、分平台合并和历史记录 |

## 1. 先检查线索来自何处

```powershell
python feeds.py
python feeds.py --offline
```

公开入口是 [YouTube 频道 Atom 订阅](https://developers.google.com/youtube/v3/guides/push_notifications)。实际读取 `https://www.youtube.com/feeds/videos.xml?channel_id=频道ID`。订阅源可能不提供播放计数，或延迟更新。榜单只比较当前采集范围。每个配置的频道失败后重试一次，继续失败时仅保留该频道原有的快照。

实测时 Netflix、Disney UK、NBA、ESPN、Linus Tech Tips、Marques Brownlee 六个频道每轮各返回 15 条。约 66 秒后再次观察，第二轮 90 条里 89 条与上一轮重合，其中 21 条计数回退。测试时间间隔很短，计数回退可能来自缓存或统计修正。这个结果验证了系统会保留变化方向，不足以判定持续热度。

### 怎么读 topics.json

- `checked` 是线索表最后更新时间，手工导入也会更新。以每条的 `collected` 判断采集时间，以 `published` 判断发布时间。频道健康状态见 `source_status`、`warnings` 和 `cached`。
- `views` 是视频播放，`impressions` 是帖子曝光。缺失数据留空。X 关键词样本只取曝光，不参与播放增速评分。
- `speed` 是发布至采集的平均播放量，单位为次/小时。单快照没有实时增速。连续快照用 `growth_delta` 记录新增播放，`growth` 为两次观测的差值除以间隔小时数。每个仍在采集范围内的条目保留最近 48 个有效观测点 `samples`。刷新失败不会新增观测点。
- `score` 是选题阅读顺序。新鲜度上限 25 分，计算为 `25 / (1 + 发布小时数 / 24)`。流量上限 75 分，计算为 `min(75, 15 × log10(1 + 每小时播放量))`。优先用相邻快照，负增长记零分。只有一次观测时，评分分母至少取 3 小时，减轻刚发布时的偶然波动。具体理由见 `reason`。分数不代表爆款概率。
- 同一视频链接去除常见追踪参数，识别 YouTube 短链与 Shorts、X 帖子 ID。不同平台在同一分类内按去除链接、标点、大小写和部分通用标签后的标题分组。含汉字标题至少 6 字符，其他至少 12 字符。保留代表条目及 `duplicates` 中的其他来源，播放量不相加。转述、翻译和同名不同事件仍需编辑辨别。

### 手工导入

将自己有权处理的线索保存为 UTF-8 JSON 数组，以下为结构示意。用原帖地址、标题和实际发布时间替换占位数据。未知的播放量留空，禁止把曝光填进播放量。

```json
[
  {"category":"科技","platform":"X","source":"手动线索","title":"请替换成实际帖子标题","url":"https://x.com/example/status/123","published":"2026-01-01T08:00:00+08:00","views":null}
]
```

运行 `python feeds.py --import-json leads.json`。网页单条导入走相同路径。Python 接口保持 `feeds.add([feeds.entry(category, platform, source, title, url, published, views, "import")])`。

### 可选授权来源

- [X 最近帖子搜索](https://docs.x.com/x-api/posts/search-recent-posts)使用 `X_BEARER_TOKEN` 和 `profiles.json` 的 `query`，检索最近 7 天内匹配的最多 10 条样本。仅在核实[计费和额度](https://docs.x.com/x-api/getting-started/pricing)并明确同意费用后，运行 `python feeds.py --from-service X --category 科技 --accept-x-cost`。不要在未授权的计划任务中使用。
- [TikTok 授权视频列表](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-list)使用具备 `video.list` 权限的 `TIKTOK_ACCESS_TOKEN`。运行 `python feeds.py --from-service TikTok --category 体育` 查询授权用户最近至多 20 条作品。该接口不提供全平台热点，分类应符合授权账号内容。

## 2. 先预演，再逐条确认

只需演示时运行以下任意命令。将 `phone` 替换为实际作品目录名。没有成片时应先完成制作。

```powershell
python publish.py --id phone --platform YouTube --visibility private
python publish.py --id phone --platform TikTok --visibility inbox
python publish.py --id phone --platform X --visibility public
```

预演读取作品目录中的 `video.mp4`、`job.json` 及可选的 `posts.json`。每个平台的文案使用对应键 `YouTube`、`TikTok` 或 `X`，未提供时使用标题。核对输出中的标题、文案、文件大小、版本摘要、可见性、账号、排期和提交状态。TikTok API 只上传视频，文案需在手机编辑页粘贴。

| 平台 | 账号和授权 | 可用模式 |
|---|---|---|
| YouTube | `YOUTUBE_ACCESS_TOKEN`，用户 OAuth 授权 `youtube.readonly` 和 `youtube.upload`。用 [channels.list](https://developers.google.com/youtube/data/reference/rest/v3/channels/list) 校验唯一频道 ID | [私享或公开上传](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert)使用 `private`、`public`。定时公开用 `scheduled --at 2027-12-01T08:00:00+08:00`，请替换为含时区的未来时刻。[定时公开](https://developers.google.com/youtube/data/reference/rest/v3/videos#status.publishAt)以私享开始。按内容选择 `--kids yes`、`--kids no` 和 `--synthetic`。 |
| TikTok | `TIKTOK_ACCESS_TOKEN`，开通 Content Posting API，使用 `user.info.basic` 和 `video.upload`。以 [用户信息](https://developers.tiktok.com/docs/en/tiktok-api-v2-get-user-info) 的 `open_id` 校验 | [投递收件箱](https://developers.tiktok.com/docs/en/content-posting-api-reference-upload-video)仅用 `inbox`。按[分片要求](https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide)传输后，查询一次[处理状态](https://developers.tiktok.com/docs/en/content-posting-api-reference-get-video-status)。需在手机上完成最终发布。 |
| X | `X_USER_ACCESS_TOKEN`，使用 OAuth 用户上下文，核对 `users.read`、`tweet.read`、`tweet.write`、`media.write` 权限。用 [users/me](https://docs.x.com/x-api/users/get-my-user) 校验数字 ID | `public` 表示授权创建帖子，受账号隐私限制。按[视频上传](https://docs.x.com/x-api/media/quickstart/media-upload-chunked)流程等待媒体处理成功，再调用[创建帖子](https://docs.x.com/x-api/posts/create-post)。确认时还须 `--accept-x-cost`。 |

### 经本人授权的实际操作

1. 只对本人有权使用的账号和素材操作。确认字幕、素材权利、事实、合成披露、计费、可见性及时间。由平台官方授权流程获取短期访问令牌。仅经当前进程环境或安全凭据管理工具提供，禁止写入命令参数、版本库、分享包和日志。
2. 为预演命令追加 `--account` 和表中规定的真实 ID。检查 `account`、`version`、`plan`、`submitted`、`pending`。文案、排期、账号、视频内容等变动会使旧计划失效。
3. 仅在管理员明确批准本次提交时，将当前会话 `STUDIO_ALLOW_PUBLISH` 设为 `1`。在已核对的同一条命令末尾提供 `--plan` 和预演返回的完整摘要，并加一次 `--confirm`。X 额外要求费用确认。完成后关闭该会话或清除开关和令牌。启用开关不代表同意公开发布，预演也不验证账号。
4. 提交前会在线核验令牌对应的账号。不符、过期或权限不足会停止。不会自动登录、刷新令牌或跨账号切换。YouTube 通过[上传会话](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol)传输文件。网络中断时不自动重复上传。

### 回执与超时

- 同一作品目录、同一平台只接收一次提交。另有 `STUDIO_DATA/.submissions` 总账，按平台、账号和视频内容 SHA-256 去重。即使更改目录名、标题或发布时间，同一账号也不会再次收到相同视频。更换账号或制作新版需使用独立作品目录。
- 开始提交前同时写入作品目录 `.pending-平台名` 与总账。中断或超时保留 `submitting` 或 `unknown`，后续提交会被拦截。请先在平台后台核查，不要删除标记反复重试。核对账号、视频和平台记录，保留现场与审计备份，再由管理员人工对账。
- 已取得平台编号的响应保存在 `receipt-平台名.json` 和总账中，含 `id`、`account`、`version`、`plan`、`visibility`、`scheduled_at`、`status`、`url` 和 `at`。`acknowledged` 只说明接口已回传编号。公开状态以平台审核及处理结果为准，TikTok 上传 ID 不等于视频 ID。

### 人工核验公开作品

在平台确认视频真实公开后，再登记公开视频 ID、原始链接及含时区的实际公开时间。私享视频、待审核内容、待执行的定时发布和 TikTok 收件箱任务均不符合条件。下方仅为格式说明，使用前须替换所有占位内容。

```powershell
python cli.py record-public --id "本地作品编号" --platform YouTube --public-id "公开视频ID" --published-at "含时区的ISO公开时间" --url "视频原始HTTPS链接" --verified
```

此命令只写本地核验记录，不联网核实，也不向平台发布。时间格式例如 `2026-12-18T19:30:00+08:00`。已人工上传的作品也可登记，原 API 回执保留不变。

- 作品目录的 `public-平台名.json` 使用 `public_verified`、`platform`、`public_id` 和 `published_at` 表示实际核验结果。登记后，同一目录同一平台的离线预演显示 `submitted=true` 及 `public_id`，即使没有 API 回执，实际上传也会被阻止。
- 记录损坏、回执与公开 ID 不符、或人工填写的 ID 与已有指标不一致时，请先核实账号与视频归属。系统会停止相关提交或查询。不要删除记录尝试重发。

## 3. 回传已发布作品的指标

```powershell
python sync_metrics.py --id phone --platform YouTube --video-id ABCD_123456
python sync_metrics.py --id phone --platform TikTok --video-id 1234567890123456789
python sync_metrics.py --id phone --platform X --video-id 1234567890123456789
```

这些命令只预演。将示例换成真实平台 ID，YouTube 和 X 已有公开核验或回执时可省略 `--video-id`。存在人工核验记录时，三个平台均要求 ID 与 `public_id` 一致。TikTok 每次都需明确提供公开视频数字 ID，收件箱任务编号不能用于查指标。仅经授权后在单条命令中加 `--confirm` 联网。查询 X 还需另加 `--accept-x-cost`。

- [YouTube videos.list](https://developers.google.com/youtube/data/reference/rest/v3/videos/list)用 `YOUTUBE_API_KEY` 查询可公开读取的播放、点赞和评论。私享作品不能仅用 API Key 查询。
- [TikTok video/query](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-query)需 `TIKTOK_ACCESS_TOKEN` 和 `video.list`，必须手填该授权用户发布后的视频数字 ID，读取播放、点赞、评论和分享。
- [X 帖子查询](https://docs.x.com/x-api/posts/get-post-by-id)用 `X_BEARER_TOKEN` 或 `X_USER_ACCESS_TOKEN`。按[指标定义](https://docs.x.com/x-api/fundamentals/metrics)，`impressions` 取帖子曝光，`views` 仅取明确匹配的单一视频媒体计数。转帖不含引用。

`metrics.json` 按平台保存最新值，`history.json` 每次成功更新追加一条快照。不要把累计值沿时间相加。未知字段保留原值或空值。`qualified`（有效播放）、`monetizable`（可计费播放）、收入、完播率及粉丝变化不从公开播放量推算，需由后台数据补齐。一个作品对应一个平台账号，勿把另一个视频的 ID 覆盖到同一条记录。

快照在已知时保留 `public_id`，`observed_fields` 只列出本次实际提供的字段。仅更新点赞、评论等计数不会将旧收入标作新观测。增长分析只统计已人工核实公开的非演示作品，同平台同一 ID 每个窗口只计一次。请尽量在公开后的 24、72、168 小时附近同批录入有效播放、完播率及累计收入，并核对成本。每个窗口取目标时长前后 10% 内最接近的有效观测。若无单独标注的取数时间，则以本地登记时间为准，延迟录入会影响结果。缺少观测字段的历史快照仍可查看，不会用于自动调权。

## 4. 离线验收与来源

运行 `python -B -m unittest discover -s tests -p test_platforms.py -v`。测试使用临时数据和模拟凭据，禁用真实网络，覆盖双快照增速、离线回退、跨平台去重、账号错误、授权过期、计划变更、网络超时、重复提交、上传状态和指标合并。模拟响应不能替代自有账号的真实联调。

参考 [Postiz 固定版本 326cae9](https://github.com/gitroomhq/postiz-app/commit/326cae9e8efc97794a8d75a42301b92425e0de50)，2026-12-23，仓库标注 [GNU AGPL v3](https://github.com/gitroomhq/postiz-app/blob/326cae9e8efc97794a8d75a42301b92425e0de50/LICENSE)。仅核对实现思路及测试入口。本项目按官方文档独立编写 Python 适配和测试，未复制、打包或运行 Postiz 代码。

| 已查阅内容 | 对应本项目的检查 |
|---|---|
| [YouTube Provider](https://github.com/gitroomhq/postiz-app/blob/326cae9e8efc97794a8d75a42301b92425e0de50/libraries/nestjs-libraries/src/integrations/social/youtube.provider.ts#L704-L745) | 区分可见性、平台受理与处理结果 |
| [TikTok Provider](https://github.com/gitroomhq/postiz-app/blob/326cae9e8efc97794a8d75a42301b92425e0de50/libraries/nestjs-libraries/src/integrations/social/tiktok.provider.ts#L443-L500) | 区分任务 ID、待处理状态和实际发布 |
| [X Provider](https://github.com/gitroomhq/postiz-app/blob/326cae9e8efc97794a8d75a42301b92425e0de50/libraries/nestjs-libraries/src/integrations/social/x.provider.ts#L656-L747) | 上传分块、媒体处理检查与发帖顺序 |
| [测试入口](https://github.com/gitroomhq/postiz-app/blob/326cae9e8efc97794a8d75a42301b92425e0de50/package.json#L40) 与 [Jest 配置](https://github.com/gitroomhq/postiz-app/blob/326cae9e8efc97794a8d75a42301b92425e0de50/jest.config.ts) | 固定版本完整目录树未见三个适配器独立的 spec/test 文件。上表所述验收均为本项目自行实现。 |
