# 一人片场 · AI Media Studio

一个人就能运转的 AI 传媒公司。你定方向、定预算、看片，其余的活由十个岗位接力完成：找热点、核对事实、写稿、审稿、配音、出片、质检、分发、记账、复盘。

[下载安装包](https://github.com/liwenchao0615/ai-media-company/releases/latest) · [English quick start](README.en.md) · [更新说明](CHANGELOG.md)

> 3.0.0 是重新写的版本。之前的 2.0.0 仍可在 [v2.0.0 发布页](https://github.com/liwenchao0615/ai-media-company/releases/tag/v2.0.0) 下载，两版的数据不通用。

![看板里的一条示例视频，右边是它的事实清单](docs/images/dashboard.png)

- **三位独立创作者**：算点科技、最后一攻（体育）、镜头之外（娱乐）。各有自己的观众、口吻、来源、档期、预算和账号。
- **先核对再出片**：画面和旁白里的每个数字都要能在资料原句里找到，或者能用算式重算出来。对不上就退回重写。
- **断电也能接着干**：每一步都存盘。重新打开后从停下的地方继续，不会重复写稿、重复出片或重复发布。
- **账算得清**：付费调用前先预留预算，用完就停。没到账的收入显示“待结算”，不会当成 0，也不会编一个数。
- **默认不发布**：分发只在这台电脑上排练。真实上传要你打开开关、授权账号，再逐条批准。

> 真实平台上传和真实收入都**还没有验证**。每项功能测到什么程度，见 [docs/verification.md](docs/verification.md)。

## 安装

需要 64 位 Python 3.12 或更新版本，约 600 MB 空间。不用装 FFmpeg，不用显卡，不用注册账号。

先从[发布页](https://github.com/liwenchao0615/ai-media-company/releases/latest)下载 `ai-media-studio-3.0.0.zip` 并解压，或者用 Git：

```
git clone https://github.com/liwenchao0615/ai-media-company.git ai-media-studio
```

进入 `ai-media-studio` 文件夹，运行：

```
python install.py
```

Windows 也可以双击 `install.cmd`。国内网络较慢时加 `--mirror`。安装会下载约 147 MB 的中文语音模型，所有内容都放在这个文件夹里，删掉文件夹就是卸载。

想让 Claude Code 随处都能调用它：

```
python install.py --as-skill
```

## 一分钟看效果

```
python mc.py demo
```

它会用随包的示例稿，从空文件夹开始走完全部流程，做出一条约 50 秒的竖屏视频，并完成三个平台的离线排练。不需要模型、账号和网络。想在看板里看这条示例：

```
python mc.py serve --demo --open
```

## 做第一条自己的视频

1. 启动看板，浏览器会打开 http://127.0.0.1:8796 。

   ```
   python mc.py serve --open
   ```

2. 在“选题”页点“重新采集”，挑一条，点“做这条”。
3. 稿子由谁来写，有三种办法：

   | 办法 | 怎么做 | 花费 |
   | --- | --- | --- |
   | AI 助手（默认） | 在 Claude Code 里打开这个文件夹，说“把等着写的稿子写完” | 用你已有的订阅，不另外收费 |
   | Claude API | 在 `.env` 里填 `ANTHROPIC_API_KEY` | 按量付费，受预算上限约束 |
   | Ollama 等本机模型 | 在 `.env` 里填 `LLM_BASE_URL` 和 `LLM_MODEL` | 免费，稿子质量取决于模型 |

   接入方法见 [docs/models.md](docs/models.md)。

4. 看片。满意就点“通过”，不满意就写一句要改什么。
5. 通过后自动排练三个平台。成片、字幕、封面和各平台文案都在 `data/productions/` 里，可以自己拿去发。
6. 手动发出去以后，在视频页登记链接。再到“分发”页粘贴平台后台的数据，利润和保本播放量就会自动算出来。

全程用命令也可以，`python mc.py --help` 列出所有命令。

## 它不会替你做的事

- 不会自动公开发布，也不会代你登录任何账号。
- 不搬运别人的视频、剧照和转播画面。画面由程序绘制，照片只用维基共享资源里的公有领域、CC0 和 CC BY 作品。
- 不保证播放量和收入。YouTube 对批量生产的低原创内容不给分成，请认真看片、加入自己的观点。

## 文档

| 想做什么 | 看这里 |
| --- | --- |
| 改创作者、来源、档期、预算 | [docs/customize.md](docs/customize.md) |
| 接入写稿模型 | [docs/models.md](docs/models.md) |
| 申请 YouTube、TikTok、X 接口 | [docs/accounts.md](docs/accounts.md) |
| 报错了 | [docs/troubleshooting.md](docs/troubleshooting.md) |
| 了解内部结构 | [docs/architecture.md](docs/architecture.md) |
| 从旧版迁移，或者退回旧版 | [docs/migration.md](docs/migration.md) |
| 用了哪些开源项目 | [docs/upstream.md](docs/upstream.md)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) |

## 许可证

代码使用 [MIT](LICENSE)。依赖、语音模型和字体各有自己的许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
