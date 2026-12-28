# 三个示例如何制片

示例使用原创文案和代码绘制的几何动画。分发包只需包含脚本、JSON 和说明。渲染时，程序在 Windows 本机生成竖屏视频、封面和字幕，不下载片段、配乐、图片、字体或模型，也不上传作品。首次安装 Python 依赖和 Windows 语言包时可能需要联网。

## 直接试播

在 Windows 版 Python 3.12 环境中，按主项目说明安装依赖。在项目根目录执行以下 PowerShell 命令。每条命令都在指定目录生成文件，重复运行会覆盖同名成品。需要保留旧版本时，请另选目录。

```powershell
python renderer.py examples/tech.json previews/tech
python renderer.py examples/sports.json previews/sports
python renderer.py examples/arts.json previews/arts
python renderer.py --verify previews/tech
```

| 输出文件 | 用途 |
| --- | --- |
| `video.mp4` | 720 × 1280、25 帧/秒、H.264 图像和 AAC 单声道语音，带画面字幕 |
| `cover.jpg` | 竖版封面，用第一镜的图形和标题制作 |
| `captions.srt` | UTF-8 字幕，按每段实际语音长度对齐。已显示画面字幕时，额外挂载可能导致双重字幕 |

单独运行渲染器只做本机制片和技术检查。若要经过选题审核、费用登记或发布检查，请从主项目的工作流进入。

## 画面和知识来源

| 文件 | 画面构思 | 可核查的依据 |
| --- | --- | --- |
| `examples/tech.json` | 手机、逐帧采样、口播麦克风、篮球轨迹和逐帧慢放 | [Adobe 帧率说明](https://www.adobe.com/creativecloud/video/discover/frame-rate.html)解释每秒帧数。[Apple 录制设置](https://support.apple.com/zh-cn/guide/iphone/iphc1827d32f/ios)说明了自动降帧的情况。固定录得 60 张，按每秒 30 张逐帧播放，时长为 2 秒。图形仅演示这个计算，导出的示例本身为 25 帧/秒。 |
| `examples/sports.json` | 两组投篮分布、命中率和得分条形图 | [NBA 统计词汇表](https://www.nba.com/news/inside-the-game-stat-glossary)和[规则第五条第一节](https://official.nba.com/rule-no-5-scoring-and-timing/)。两组均为假设，忽略罚球，命中率相同但得分相差 5 分。 |
| `examples/arts.json` | 自绘卧室、海岸、声波、音视频双轨和移动播放头 | [Adobe 关于 J-cut 与 L-cut 的说明](https://www.adobe.com/creativecloud/video/post-production/cuts-in-film/l-and-j-cut.html)介绍声音切点可早于或晚于画面。海浪声用动画示意。音轨只有中文解说。 |

每份 JSON 的 `source` 是主题依据，`references` 提供核查链接，`evidence` 记录结论与假设，`rights` 记录素材来源。网页用于核对事实，示例没有打包网页内容或引用其素材。镜头中的数字、图表和图案与示例主题对应。换成新选题时，删除各镜头的 `visual` 字段会自动依次使用分类图案、放大镜、示例卡片、天平和清单。也可以单独指定 `lens`、`example`、`compare`、`summary`。如直接使用带数字的专用动画，请同步检查代码中的数值和字幕。

## 本机资源和授权边界

- 脚本与三份 JSON 中的原创内容随项目许可证分发。未打包第三方视频、图片、音乐、字体、语音库、FFmpeg 可执行文件或第三方源代码。外部资料的链接只用于核查。
- [imageio-ffmpeg 的平台安装包](https://pypi.org/project/imageio-ffmpeg/)包含 FFmpeg 可执行文件。渲染器首先读取 `IMAGEIO_FFMPEG_EXE` 指定的完整文件路径，再尝试 imageio-ffmpeg 和系统可执行文件。手动安装可参考 [FFmpeg 官方下载页列出的 Windows 构建](https://www.ffmpeg.org/download.html)。需支持 libx264、AAC、loudnorm 和 showinfo，无需另装 ffprobe。
- 画面文字从 Windows 系统或当前用户的字体目录读取。中文优先使用 Noto Sans SC 或微软雅黑，数字优先使用 Segoe UI。可以把 `MEDIA_FONT_DIR` 设为装有 `NotoSansSC-Regular.ttf` 和 `NotoSansSC-Bold.ttf` 的本机目录。项目不附送字体文件。
- 旁白通过桌面版 Windows SAPI 生成。测试使用 Microsoft Huihui Desktop。若缺少语音，先查看 [Microsoft 简体中文语音说明](https://support.microsoft.com/en-us/accessibility/windows/narrator/appendix-a-supported-languages-and-voices)，安装简体中文语音合成组件，再检查下方命令是否列出语言代码 `804` 或 `0804`。讲述人中的自然语音未必出现在桌面 SAPI 中。
- 第三方软件、字体和语音组件各自有使用条款。发布前，按实际设备及用途核查配音和字体的使用条件、平台对合成内容的标注要求。自行引入其他素材时，请另存来源、许可范围和凭据，并同步更新 `rights`。

```powershell
python -c "import renderer; print(renderer.get_ffmpeg())"
python -c "import win32com.client as c; print([(v.GetDescription(), v.GetAttribute('Language')) for v in c.Dispatch('SAPI.SpVoice').GetVoices()])"
```

## 自己写分镜

每个分镜有三项必填文字。`headline` 和 `highlight` 是画面上的两行短标题，各不超过 40 个字，`text` 是本镜配音，最多 100 个字。建议标题在 13 字内，优先一镜一句。每个作品支持 1 至 12 镜。

可选字段 `visual` 决定插图。新题材可以留空，让首镜按栏目选用篮球、剪辑或芯片图标，后面轮流用通用图形。也能逐镜指定 `lens` 放大观察、`example` 举例、`compare` 比较、`summary` 总结。示例中的帧率、球场和音轨等专用图形有固定含义，变更内容时请检查其中的数字和标签。新增自定义图形可扩展 `renderer.py` 的 `graphic` 分支及 `app.js` 的 `visualLabels`。

## 如何判断是否成功

`renderer.render(job_path, outdir)` 在临时目录完成编码和检查，全部通过后移出三份成品。返回值中的 `verification` 是检查结果。也可对现有成品执行 `renderer.verify(outdir)` 或使用 `--verify`。失败时会抛出异常，命令行返回非零退出码。

检查覆盖封面尺寸和格式、视频逐帧完整解码与时间戳、音频轨存在及非静音、音画时长差、SRT 序号与时间范围、字幕片段内是否存在可检测的声音。结果中的音量以 16 kHz 单声道检查信号为准，单位为 dBFS。程序不会识别人声是否逐字读对，也不会自动验证新闻事实、图文含义或素材许可。公开发布前，仍需看完影片并听一遍读音。

```powershell
python -m unittest discover -s tests -p test_renderer.py -v
```
