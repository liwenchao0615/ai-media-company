# 第三方声明与选型依据

项目原创代码和示例采用 [MIT](LICENSE)。ZIP 分发源码、清单及测试，安装时获取依赖。下表给出审阅快照的提交日，实际安装版本以哈希锁文件为准。未将上游仓库整体或其示例数据复制到本项目。

| 上游与审阅版本 | 审阅内容 | 本项目决策 |
| --- | --- | --- |
| LangGraph · 2026-12-26 · [MIT](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/LICENSE) | [StateGraph](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/libs/langgraph/langgraph/graph/state.py) · [运行测试](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/libs/langgraph/tests/test_pregel.py) | **运行依赖**。安装 [langgraph 1.3.6](https://pypi.org/project/langgraph/1.3.6/)，使用原版 StateGraph、条件路由、compile 和 invoke。项目自行实现 SQLite 版本、调度及任务锁。无需托管服务。图执行顺序由 [工作流测试](tests/test_workflow.py) 验证 |
| Prefect · 2026-12-23 · [Apache-2.0](https://github.com/PrefectHQ/prefect/blob/07bc6a2475faab33cf21a4a7b02629baba45b300/LICENSE) | [任务](https://github.com/PrefectHQ/prefect/blob/07bc6a2475faab33cf21a4a7b02629baba45b300/src/prefect/tasks.py) · [测试](https://github.com/PrefectHQ/prefect/blob/07bc6a2475faab33cf21a4a7b02629baba45b300/tests/test_tasks.py) | 评估重试与缓存边界。单机用数据库唯一时段与有限重试，未引入第二套执行服务 |
| MoneyPrinterTurbo · 2026-12-28 · [MIT](https://github.com/harry0703/MoneyPrinterTurbo/blob/932a990aa65378e9929ca6e7ebb8770c01ef170d/LICENSE) | [制片任务](https://github.com/harry0703/MoneyPrinterTurbo/blob/932a990aa65378e9929ca6e7ebb8770c01ef170d/app/services/task.py) · [制片测试](https://github.com/harry0703/MoneyPrinterTurbo/blob/932a990aa65378e9929ca6e7ebb8770c01ef170d/test/services/test_video.py) | 研究语音、字幕和视频的交接。自写本地几何图形和检查器，省去第三方素材下载及额外服务 |
| Postiz · 2026-12-28 · [AGPL-3.0](https://github.com/gitroomhq/postiz-app/blob/06fb2b78ab93970614b8538e51b6df92b0e62830/LICENSE) | [YouTube](https://github.com/gitroomhq/postiz-app/blob/06fb2b78ab93970614b8538e51b6df92b0e62830/libraries/nestjs-libraries/src/integrations/social/youtube.provider.ts) · [TikTok](https://github.com/gitroomhq/postiz-app/blob/06fb2b78ab93970614b8538e51b6df92b0e62830/libraries/nestjs-libraries/src/integrations/social/tiktok.provider.ts) | 只研究平台流程。无 Postiz 代码、服务或运行依赖。独立按平台文档实现 Python 适配器。另见 [平台测试记录](docs/PLATFORMS.md) |

## 安装阶段取得的组件

- [依赖清单](docs/DEPENDENCIES.md) 列出基础环境。Flask 和 Waitress 提供本地网页，Pillow 绘图，pywin32 调用系统语音，imageio-ffmpeg 取得 [FFmpeg](https://ffmpeg.org/legal.html)。FFmpeg 的构建选项和所含编解码器影响再分发条款。项目不随包分发二进制文件。另行打包虚拟环境或可执行文件前须核对对应发行版及源代码提供义务。
- 可选 [Qwen 2.5 1.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) 权重约 1.12 GB，参见模型卡及其 Apache-2.0 许可。可选 [llama-cpp-python 0.3.2](https://github.com/abetlen/llama-cpp-python/tree/v0.3.2) 和 [diskcache 5.6.3](https://pypi.org/project/diskcache/5.6.3/) 使用各自包内许可。模型和相关 wheel 未打入 ZIP。
- 系统字体、语音和自选服务由使用者提供，公开或商业使用前应核对适用条款。示例仅保留事实核查链接、原创文本和程序画面，详见 [制片说明](docs/VISUALS.md)。平台名称用于标注支持的接口。

## LangGraph license notice

以下内容取自安装的 langgraph 1.3.6 许可文件。

```text
MIT License

Copyright (c) 2024 LangChain, Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
