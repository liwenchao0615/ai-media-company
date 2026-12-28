# 平台账号

规则核对于 2026-12-28，以官方页面为准。

真实上传的代码按官方文档编写，并用本机仿真平台测过，**还没有用真实账号跑过**。第一次请只发一条“私密”视频，检查无误再说。不接账号也不影响找题、出片和排练。

## 真实上传要过三关

1. `.env` 里写 `PUBLISH_MODE=live`，然后重启看板。看板自己不能打开这个开关。
2. 你在自己的终端里运行 `connect`，在平台官网登录并授权。
3. 在视频页对“这条视频、这个平台、这个可见范围”点批准，再点上传。

少一关都不会上传。上传结果不明时，系统标成“结果不明”，先去平台核对，绝不直接重传。

令牌由程序自动续期。在 Windows 上，令牌用系统的 DPAPI 加密，只有你这个用户能读。在 macOS 和 Linux 上，它是一个只有你能读的文件，没有加密。

## YouTube

1. 打开 [Google Cloud 控制台](https://console.cloud.google.com/)，新建项目，启用 YouTube Data API v3 和 YouTube Analytics API。
2. 配置 OAuth 同意屏幕，把自己的谷歌账号加为测试用户。
3. 创建 OAuth 客户端，类型选“桌面应用”。把 ID 和密钥填进 `.env` 的 `YOUTUBE_CLIENT_ID` 和 `YOUTUBE_CLIENT_SECRET`。
4. 运行下面的命令，在谷歌的页面里登录。`tech-main` 是 `config/creators.yaml` 里的账号代号。

   ```
   python mc.py connect youtube --account tech-main
   ```

需要知道：

- 同意屏幕停在“测试”状态时，授权 7 天过期，要重新运行第 4 步。
- 上传额度每天 100 次，太平洋时间零点重置。搜索每天 100 次。
- 从 2026-11-02 起，未经审核的项目上传也不再强制私密，**不写可见范围就会公开**。程序每次都写明，默认“私密”。
- 每次上传都会标记“含 AI 生成内容”。
- 分成门槛：1000 名订阅者，再加近 12 个月 4000 小时有效观看，或近 90 天 1000 万次合格 Shorts 播放。[批量生产的低原创内容不能分成](https://support.google.com/youtube/answer/1311392)。
- 只想看 YouTube 热门榜，不发视频：建一个 API 密钥填到 `YOUTUBE_API_KEY` 就行。

## TikTok

**建议手动发。** 官方[内容分享规则](https://developers.tiktok.com/doc/content-sharing-guidelines)写明，不接受只给自己或团队账号使用的上传工具，所以个人应用很难通过审核。视频页有“手动发布步骤”，照着做大约两分钟。

已经有获批应用的，这样接：

1. 在 [TikTok for Developers](https://developers.tiktok.com/) 的应用里添加 Content Posting API，回调地址填 `http://127.0.0.1:8791/callback/`。
2. 把 `TIKTOK_CLIENT_KEY` 和 `TIKTOK_CLIENT_SECRET` 填进 `.env`，运行 `python mc.py connect tiktok --account tech-main`。

需要知道：

- 默认发到“草稿箱”，由你在 TikTok 里完成最后一步。24 小时内最多 5 条草稿。
- 审核通过前，直接发布的视频只有自己能看。
- 接口不提供收入数据，请从后台导出后用“粘贴数据表”导入。
- 热榜接口只开放给非商业研究。看到好题，把视频链接写进 `config/tiktok_watchlist.txt`，程序会用官方接口读取标题。
- 创作者奖励计划要求视频至少 1 分钟，并且只开放给部分国家，中国不在名单里。

## X

1. 在 [X 开发者平台](https://docs.x.com/x-api/getting-started/pricing)开通按量付费，创建 OAuth 2.0 公开客户端，回调地址填 `http://127.0.0.1:8791/callback/`。
2. 把客户端 ID 填到 `X_CLIENT_ID`，运行 `python mc.py connect x --account tech-main`。

费用会记进账本，并受预算约束：发一条 0.015 美元，正文带链接是 0.20 美元，读自己的帖子每条 0.001 美元。所以程序发帖不带链接。

手动发帖不收接口费。

想采集 X 热点：填 `X_BEARER_TOKEN`，再把 `config/creators.yaml` 里 `x_search` 的 `enabled` 改成 `true`。每读一条帖子 0.005 美元。

## 保管好密钥

- 不要把 `.env` 发给任何人，也不要贴进聊天。录屏时别打开它。
- 看板和流水只显示“已配置”或“未配置”，日志里的令牌会被遮住。
- 怀疑泄露时，先到平台后台撤销，再运行 `python mc.py disconnect 平台 --account 代号` 删除本机保存的授权。
