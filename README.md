# 一人片场 · AI Media Company

[**下载 Windows 版 v2.0.0 ZIP**](https://github.com/liwenchao0615/ai-media-company/releases/download/v2.0.0/ai-media-company-2.0.0.zip) · [发布说明与校验值](https://github.com/liwenchao0615/ai-media-company/releases/tag/v2.0.0) · [English](README.en.md) · [Skill 指令](SKILL.md) · [运营手册](docs/OPERATIONS.md) · [MIT](LICENSE)

[![Windows 自动测试](https://github.com/liwenchao0615/ai-media-company/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/liwenchao0615/ai-media-company/actions/workflows/test.yml)

**一个人怎么同时做科技、体育和娱乐三个短视频栏目？** 先用同一张工作台挑选题、改分镜。确认事实和素材后，程序在本机生成中文配音、动画、字幕、封面和竖屏视频。你可以在 Codex 里调用这个 Skill，也能只用浏览器。

![三个独立示例的实际输出，依次为手机帧率、篮球计分和电影剪辑](docs/images/showcase.gif)

上图由三条实际 MP4 并排抽帧制作，静音加速展示。原片为 720 × 1280、25 帧/秒，含中文语音和字幕。**首次试做无需 API Key、平台账号或大模型。** 安装依赖后可以断网出片。

| 内置栏目 | 点击查看对应的分镜和依据 | 本次成片 | 字幕 |
| --- | --- | ---: | ---: |
| 算点科技 | [手机拍视频，30 帧还是 60 帧？](examples/tech.json) | 22.80 秒 | 10 段 |
| 最后一攻 | [同样十投五中，得分为什么差五分？](examples/sports.json) | 24.00 秒 | 11 段 |
| 镜头之外 | [如何用声音让观众提前进入下一场戏？](examples/arts.json) | 22.80 秒 | 10 段 |

## 从下载到第一条短片

### 1. 准备电脑

- **Windows x64**，安装 [Python 3.12 x64](https://www.python.org/downloads/windows/)，安装时选中将 Python 加入 PATH。可在 PowerShell 中运行 `python -V` 检查版本。
- 中文配音使用桌面版简体中文 SAPI，如 Microsoft Huihui Desktop。缺少时先按 [语音和字体说明](docs/VISUALS.md) 安装。画面使用微软雅黑或 Noto Sans SC 和 Segoe UI。
- 初次安装需要联网。macOS、Linux 和 Windows ARM 尚未验证，当前配音依赖 Windows。

### 2. 下载并选择安装方式

[下载 ZIP](https://github.com/liwenchao0615/ai-media-company/releases/download/v2.0.0/ai-media-company-2.0.0.zip)，右键选择 **全部解压**。在解压后的文件夹找到 `SKILL.md` 和几个 `.cmd` 文件。请使用本机可写的短路径，例如 `D:\studio`。

**选择一种安装方式**，避免同时打开两个工作室。

| 用途 | 第一次运行 | 下次打开 |
| --- | --- | --- |
| 在 Codex 中调用 Skill | 双击 `Install-Skill.cmd`。它把干净源码复制到个人目录 `%USERPROFILE%\.agents\skills\ai-media-company`，再从那里安装和启动 | 在该目录双击 `Start.cmd`，或让助手调用 `$ai-media-company` |
| 只用网页和命令行 | 双击解压目录的 `Install.cmd` | 同目录双击 `Start.cmd` |

安装脚本只在项目目录创建 `.venv`，保留既有同名 Skill。若已有安装，先备份旧版本及数据，再选择新目录试跑，避免覆盖。首次安装后重新打开 Codex 会话。找不到 Skill 时核对安装目录下是否直接包含 `SKILL.md`。只需网页时无需安装 Codex。

### 3. 生成第一条视频

1. 保留启动窗口。安装成功后会自动打开 [本地工作台](http://127.0.0.1:8797/)。
2. 选择 **科技**，点 **一键试跑示例**。等到「最近任务」显示 **已成片**。随包提供的是已审分镜，语音和视频在你的电脑上生成。
3. 到 **作品库** 播放 MP4，下载 SRT、封面和分镜。打开 **发布中心**，检查三份文案、可见性和本地预演。此步骤没有上传。经营账本默认隔离示例。
4. 在 **新建作品** 填写你自己的分镜、证据链接和素材说明。在 **创作审校** 校对、修改、通过后制作。要用 AI 自动起稿，请看下一节。
5. 结束工作时在启动窗口按 `Ctrl+C`。进程退出后定时任务停止。

默认输出在安装目录下的 `data\作品编号\`。其中 `video.mp4` 是成片，`captions.srt` 是字幕，`cover.jpg` 是封面，`job.json` 保存分镜，`posts.json` 保存各平台文案。语音不同，片长可能略有差别。

![使用三个内置示例后的运营总览，包括已生成的三条作品、三个栏目和离线预演记录](docs/images/dashboard.jpg)

### 4. 用自己的选题试一次

装好 Skill 后，新开 Codex 会话，复制下面的提示词。

```text
用 $ai-media-company 给「最后一攻」做一条 20 秒左右的篮球科普。
题目是「为什么两个人都进了四个球，得分还能差四分？」
用假设算例，说明是否包含罚球，提供计分规则的原始链接。
先给我看每一镜的画面、旁白、依据和预计费用，等我确认版本。
审核通过后在本机制作 MP4、封面和字幕，再分别写三份平台文案。
只做离线预演，不使用付费服务，不上传。
```

只用网页也可以完成同样的工作。在「新建作品」填写标题、来源、依据和授权说明，添加分镜。保存后到「创作审校」查看检查结果，按需退回或修改，确认最新版本后制作。播放完整视频，再到「发布中心」检查三份文案。

## AI 起稿与每日工作

- 在**实际使用的安装目录**双击 `Install-Model.cmd`，联网安装可选的 Qwen 2.5 1.5B 量化模型，权重约 1.12 GB，下载完成后校验 SHA-256。重启工作台。也可把 `STUDIO_OLLAMA_MODEL` 设为已经在本机运行的 Ollama 模型名。可选云端编剧见 [用量与对账](docs/PROVIDERS.md)，默认关闭。
- 点 **刷新选题** 读取六个公开 YouTube 频道，第二次观测后才有区间增量。按三个栏目分别筛选。X 与 TikTok 支持导入或按权限查询。榜单覆盖当前样本，无法代表全网。
- 给选题加上角度、事实和授权依据。两个模型角色分别确定切入点、写分镜。规则检查缺项和重复，用户负责核实事实、权利及最终表达。小模型可能编错比分、数字或重复句子，可退回重写两次，也能手动改稿。
- 成片采用程序绘制的竖屏图形和中文语音。三个内置故事有专门动画，新题材用通用图形或扩展 [画面模块](docs/VISUALS.md)。没有自动下载、剪切他人视频的步骤。
- **设置** 可改预算、启用定时采集和起稿，默认关闭。`profiles.json` 设定每个栏目的受众、来源、排期与预算，`prompts.json` 定义编辑和编剧的输入输出。改完重启。运营决策和核算口径见 [运营手册](docs/OPERATIONS.md)。

## 实际运行效果与边界

系统用 LangGraph 串起选题编辑、编剧、检查、制片和预演。模型负责提出角度与撰写分镜，程序负责采集、去重、预算、素材合成、解码检查和记账。人工审稿是原创作品的必经步骤。

| 环节 | 当前版本的实测结果 |
| --- | --- |
| 干净安装 | 在独立目录重装，初始没有作品和模型。内置示例均已输出可解码的 MP4、SRT 和 JPG。另用自写体育稿测试退回、修订、审核和制作 |
| 选题采集 | 一次运行从 6 个 YouTube 公开频道读取 90 条线索。来源播放量只用于筛选。X、TikTok 可手工导入，授权接口仅做模拟测试 |
| 本地 AI 写稿 | 另一次使用 Qwen 2.5 1.5B 的流程中，3 条稿件共调用本机模型 7 次，输入 2,154、输出 637，合计 2,791 Token。编辑修正了重复旁白和错误的投篮次数。开箱示例使用固定稿件，消耗 0 个模型 Token |
| 发布中心 | 三条作品各有 YouTube、TikTok、X 三份本地预演，合计 9 份。没有真实平台上传或公开发布回执。实际发布需另行配置授权并逐条确认，详见 [平台接入](docs/PLATFORMS.md) |
| 经营账本 | 模型用量按作品记录。添加素材、电费、人工等实际开支及平台结算后可看净利润、ROI 和回本线。收入未知时保留空值，示例与经营数据分开 |

**账本验算**　假设一条片子共花 6 元，两个平台合计 4,000 次有效播放，每千次到手 2 元。账本应显示收入 8 元、净利润 2 元、ROI 33.33%，回本需 3,000 次有效播放。这是隔离测试用例，项目尚无实际收入或盈利验证。

## PowerShell 复现

在安装目录执行。已用图形方式安装时跳过第一行。其他文档中的 `python` 指这里的虚拟环境解释器。

```powershell
python bootstrap.py
$p = '.\.venv\Scripts\python.exe'
& $p cli.py status
& $p cli.py demo --category 科技
& $p cli.py list
& $p studio.py --open
```

离线验收不会把测试数据写入你的作品库。

```powershell
$p = '.\.venv\Scripts\python.exe'
& $p -m unittest discover -s tests -v
& $p selftest.py --render
```

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 找不到 Python 或 wheel 不匹配 | 安装 [CPython 3.12 Windows x64](https://www.python.org/downloads/windows/)，用 `python -V` 或 `py -3.12 -V` 检查。首次安装要连通 PyPI，校验失败时保留锁文件并检查代理 |
| 缺语音或字体 | 按 [制片诊断](docs/VISUALS.md) 检查 SAPI 是否列出简体中文语音。仅安装讲述人自然语音可能无效 |
| 打开旧工作台或端口占用 | 关闭旧窗口，或设置 `$env:STUDIO_PORT='8798'` 后启动，再访问对应端口 |
| 模型不可用 | 核对模型路径和安装结果。仍可手工写稿、调用当前助手或试跑教学示例 |
| 余额、收入或 ROI 为空 | 查看是否缺成本、缺任一平台收入、存在待核查回执或分母为零。不要把缺失值填成零 |
| 任务中断 | 查运行记录及 `cli.py show --id ID`。本地制作可恢复，云端请求和提交结果不明时先核查账单或平台后台 |

## 数据和开源

工作台仅监听本机回环地址，不要转发到公网。本机其他进程也可能访问本地工作台。默认业务数据在 `data/`，权重在 `models/`。可用 `STUDIO_DATA` 和 `STUDIO_MODELS` 指向独立目录。备份前停止工作台，保留整份数据目录。`.env.example` 是配置清单，程序只读取进程环境。禁止提交真实密钥、账户信息、业务数据或受限素材。

- [旧版数据迁移与回滚](docs/MIGRATION.md) · [版本记录](CHANGELOG.md) · [报告问题](https://github.com/liwenchao0615/ai-media-company/issues)
- [许可证](LICENSE) · [第三方声明和源码选型](THIRD_PARTY_NOTICES.md) · [依赖清单](docs/DEPENDENCIES.md) · [开发和打包](CONTRIBUTING.md)
