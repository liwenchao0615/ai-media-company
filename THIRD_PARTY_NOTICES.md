# 第三方组件和许可证

本仓库和安装包里**只有本项目自己的代码、图标、示例稿和测试**，不含下面任何组件的文件。它们在安装时从各自的官方地址下载，各自适用自己的许可证。

如果你要把装好的整个文件夹（含 `.venv`、`models`）转给别人，请先看“需要留意的”一节。

## 安装时下载的模型和字体

| 组件 | 许可证 | 来源 |
| --- | --- | --- |
| Kokoro v1.1-zh 语音模型（int8，由 sherpa-onnx 项目打包） | Apache-2.0 | https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh |
| Noto Sans SC 字体，系统没有时才下载 | OFL-1.1 | https://github.com/notofonts/noto-cjk |

## 出片时使用的素材

照片来自维基共享资源，只选公有领域、CC0 和 CC BY 的。CC BY-SA 会约束整条视频，所以跳过。作者和许可证写在画面角落和视频说明里，原始链接存在数据库里。背景音乐、音效、图标和背景图案都由程序计算生成。

## Python 依赖

版本锁定在 `requirements.lock`，共 64 个。

| 组件 | 版本 | 许可证 | 主页 |
| --- | --- | --- | --- |
| aiosqlite | 0.22.1 | MIT | https://github.com/omnilib/aiosqlite |
| annotated-types | 0.9.0 | MIT | https://github.com/annotated-types/annotated-types |
| anthropic | 2.25.0 | Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python |
| anyio | 4.16.0 | MIT | https://github.com/agronholm/anyio |
| blinker | 1.9.0 | MIT | https://github.com/pallets-eco/blinker/ |
| certifi | 2026.11.20 | MPL-2.0 | https://github.com/certifi/python-certifi |
| charset-normalizer | 3.5.3 | MIT | https://github.com/jawah/charset_normalizer |
| click | 8.5.1 | BSD-3-Clause | https://github.com/pallets/click/ |
| colorama | 0.4.6 | BSD-3-Clause | https://github.com/tartley/colorama |
| distro | 1.9.0 | Apache-2.0 | https://github.com/python-distro/distro |
| docstring_parser | 0.18.0 | MIT | https://github.com/rr-/docstring_parser |
| Flask | 3.1.3 | BSD-3-Clause | https://github.com/pallets/flask/ |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| httpcore | 1.0.9 | BSD-3-Clause | https://github.com/encode/httpcore |
| httpcore2 | 2.18.3 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| httpx | 0.29.0 | BSD-3-Clause | https://github.com/encode/httpx |
| httpx2 | 2.18.3 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| idna | 3.22 | BSD-3-Clause | https://github.com/kjd/idna |
| imageio-ffmpeg | 0.8.2 | BSD-2-Clause（下载的 FFmpeg 程序是 GPL） | https://github.com/imageio/imageio-ffmpeg |
| iniconfig | 2.3.1 | MIT | https://github.com/pytest-dev/iniconfig |
| itsdangerous | 2.2.0 | BSD-3-Clause | https://github.com/pallets/itsdangerous/ |
| Jinja2 | 3.1.6 | BSD-3-Clause | https://github.com/pallets/jinja/ |
| jiter | 0.21.0 | MIT | https://github.com/pydantic/jiter |
| jsonpatch | 1.49 | BSD-3-Clause | https://github.com/stefankoegl/python-json-patch |
| jsonpointer | 3.13 | BSD-3-Clause | https://github.com/stefankoegl/python-json-pointer |
| langchain-core | 1.9.7 | MIT | https://github.com/langchain-ai/langchain |
| langchain-protocol | 0.0.22 | MIT | https://github.com/langchain-ai/agent-protocol/tree/main/streaming |
| langgraph | 1.3.6 | MIT | https://github.com/langchain-ai/langgraph |
| langgraph-checkpoint | 4.4.2 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint |
| langgraph-checkpoint-sqlite | 3.2.0 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-sqlite |
| langgraph-prebuilt | 1.2.0 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/prebuilt |
| langgraph-sdk | 0.4.17 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/sdk-py |
| langsmith | 0.18.3 | MIT | https://github.com/langchain-ai/langsmith-python |
| MarkupSafe | 3.0.4 | BSD-3-Clause | https://github.com/pallets/markupsafe/ |
| meteorjson | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) | https://github.com/trailofbits/meteorjson |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://github.com/numpy/numpy |
| opentelemetry-api | 1.46.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api |
| ormsgpack | 1.13.1 | Apache-2.0 OR MIT | https://github.com/ormsgpack/ormsgpack |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| pillow | 13.0.0 | MIT-CMU | https://github.com/python-pillow/Pillow |
| pluggy | 1.7.0 | MIT | https://github.com/pytest-dev/pluggy |
| pydantic | 2.14.4 | MIT | https://github.com/pydantic/pydantic |
| pydantic_core | 2.50.5 | MIT | https://github.com/pydantic/pydantic-core |
| Pygments | 2.21.1 | BSD-2-Clause | https://github.com/pygments/pygments |
| pytest | 9.2.0 | MIT | https://github.com/pytest-dev/pytest |
| python-dotenv | 1.2.4 | BSD-3-Clause | https://github.com/theskumar/python-dotenv |
| PyYAML | 6.0.5 | MIT | https://github.com/yaml/pyyaml |
| requests | 2.34.2 | Apache-2.0 | https://github.com/psf/requests |
| requests-toolbelt | 1.0.0 | Apache-2.0 | https://toolbelt.readthedocs.io/ |
| sherpa_onnx | 2.0.4 | Apache-2.0 | https://github.com/k2-fsa/sherpa-onnx |
| sherpa-onnx-core | 2.0.4 | Apache-2.0 | https://github.com/k2-fsa/sherpa-onnx |
| sniffio | 1.3.1 | MIT OR Apache-2.0 | https://github.com/python-trio/sniffio |
| sqlite-vec | 0.1.9 | MIT OR Apache-2.0 | https://github.com/asg017/sqlite-vec |
| tenacity | 9.2.1 | Apache-2.0 | https://github.com/jd/tenacity |
| truststore | 0.10.5 | MIT | https://github.com/sethmlarson/truststore |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| typing-inspection | 0.4.5 | MIT | https://github.com/pydantic/typing-inspection |
| tzdata | 2026.6 | Apache-2.0 | https://github.com/python/tzdata |
| urllib3 | 2.8.1 | MIT | https://github.com/urllib3/urllib3 |
| uuid_utils | 1.3.0 | BSD-3-Clause | https://github.com/aminalaee/uuid-utils |
| websockets | 17.4 | BSD-3-Clause | https://github.com/python-websockets/websockets |
| Werkzeug | 3.1.9 | BSD-3-Clause | https://github.com/pallets/werkzeug/ |
| xxhash | 4.1.0 | BSD-2-Clause | https://github.com/ifduyue/python-xxhash |
| zstandard | 0.26.0 | BSD-3-Clause | https://github.com/indygreg/python-zstandard |

## 需要留意的

- **FFmpeg**：`imageio-ffmpeg` 下载的 FFmpeg 程序包含 x264，适用 GPL。本项目把它当成独立程序调用。转交含有它的文件夹时，要按 GPL 附上许可证和源码获取方式。
- **语音模型压缩包**：里面带有 `espeak-ng-data` 文件夹，它来自 GPL-3.0 的 espeak-ng。本项目没有使用这个文件夹。
- **MPL-2.0**：`certifi` 和 `meteorjson` 没有被修改，直接使用不影响本项目的许可证。

## 参考过、但没有使用代码的项目

Prefect（Apache-2.0）、MoneyPrinterTurbo（MIT，© 2024 Harry）、Postiz（AGPL-3.0，© 2025 Nevo David）。选择过程见 [docs/upstream.md](docs/upstream.md)。
