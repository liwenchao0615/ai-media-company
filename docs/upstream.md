# 用了哪些开源项目，为什么

2026-12-28 读过下面四个项目在所列版本的实现、测试、维护记录和许可证。

| 项目 | 版本和提交 | 许可证 | 读了哪里 | 决定 |
| --- | --- | --- | --- | --- |
| [LangGraph](https://github.com/langchain-ai/langgraph) | 1.3.6，`2d0dc8c66c5b11e74e58dbe7fa01a09b28158d26` | MIT | `libs/langgraph/langgraph/graph/state.py`、中断与检查点 | **作为依赖使用**，负责核心流程 |
| [Prefect](https://github.com/PrefectHQ/prefect) | 3.9.9，`fcb26ef4c0e029b7f374c0099aa056c663e56e50` | Apache-2.0 | `src/prefect/tasks.py` | 不用 |
| [MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) | v1.3.14，`981eb45ad52f296f5ef04fdd34080eba1f539980` | MIT | `app/services/task.py` | 不用代码，采纳一条做法 |
| [Postiz](https://github.com/gitroomhq/postiz-app) | v2.31.0，`fac8de3eda2c79babfba1e962f0e4730479120e7` | AGPL-3.0 | `libraries/nestjs-libraries/src/integrations/social` | 不用，不复制任何代码 |

## LangGraph：接进核心流程

- 位置：`studio/flow.py`。八个步骤是一张 `StateGraph`，每条视频是一个线程，状态用 `langgraph-checkpoint-sqlite` 存在本机。
- 没有修改它的源码，只用公开接口：`StateGraph`、`interrupt`、`Command(resume=...)`、`RetryPolicy`、`SqliteSaver`。
- 证明它真的在运行：`tests/test_flow.py` 的 `test_langgraph_really_holds_the_state` 检查图的类型、停住的步骤、检查点数量和历史顺序。`tests/test_restart.py` 在五个时刻杀掉进程，再从检查点恢复。
- 代价：带来约 20 个只有它才需要的间接依赖。它依赖的 `langsmith` 可以把运行记录发到外部服务，程序启动时就把相关开关全部关掉，见 `studio/config.py`。

读源码时发现、并在代码里专门处理的几点：

1. 恢复时，停住的步骤会从第一行重跑，所以每一步都要能重复执行。
2. 中断是用异常实现的，宽泛的 `except Exception` 会把它吞掉。
3. 写进状态的陌生字段会被悄悄丢弃。
4. 对已经停住的线程传空输入，会跳过等待。恢复前要先核对当前的中断编号。
5. 上游没有“文件数据库 + 重启进程”的测试，所以这里自己补了。

## Prefect：不用

它的重试和缓存设计很好，但直接依赖有 57 个，还包含统计上报组件。一个人在一台电脑上用不到，而且会和 LangGraph 重复。

## MoneyPrinterTurbo：只采纳一条做法

它重启后不会自动继续没发完的多平台发布，避免重复发帖。这里也这样做：重启后，正在真实上传的一律标成“结果不明”，由人核对。

它附带的歌曲和字体没有清楚的再分发许可，没有使用。

## Postiz：不用

AGPL-3.0 要求联网提供服务时公开全部源码，和本项目打算用的 MIT 不合。三个平台的上传代码是照官方文档重新写的，见 `studio/platforms.py` 开头列出的页面。

## 其他直接依赖

| 组件 | 用途 | 许可证 |
| --- | --- | --- |
| sherpa-onnx 2.0.4 | 在本机运行语音模型。这一版已经不含 GPL 的 espeak-ng | Apache-2.0 |
| Kokoro v1.1-zh 语音模型 | 中文配音，安装时下载 | Apache-2.0 |
| imageio-ffmpeg 0.8.2 | 提供 FFmpeg 程序，由 pip 下载 | BSD-2-Clause，FFmpeg 本身是 GPL |
| Flask 3.1.3 | 看板 | BSD-3-Clause |
| Pillow、NumPy | 逐帧绘制画面 | MIT-CMU、BSD-3-Clause 等 |
| anthropic 2.25.0 | 填了密钥才会用到 | Apache-2.0 |
| Noto Sans SC | 字体，系统里没有时下载 | OFL-1.1 |

留意：`meteorjson` 是 `orjson` 的临时替代品，维护者说明只维护到 2027-05-31。它由 LangGraph 间接引入，到期前应升级 LangGraph 并重新生成锁定文件。
