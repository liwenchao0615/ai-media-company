# 开发与发布

本地开发使用 Windows x64 和 CPython 3.12。先执行 `python bootstrap.py`。使用独立的临时 `STUDIO_DATA`。不要用真实账号、真实账单或付费模型跑测试。录入问题时只提供脱敏后的复现步骤和错误类别。

```powershell
$p = '.\.venv\Scripts\python.exe'
& $p -m unittest discover -s tests -v
& $p selftest.py --render
node --check app.js
python release.py
```

`selftest.py --render` 需要中文桌面语音和字体。在没有这些组件的托管 Windows runner 上，CI 只跑快速自检、隔离测试、JS 语法和打包。不要将 CI 通过当作实机配音验收。

1. 新增栏目同时更新 `profiles.json` 和回归用例。修改平台写操作要覆盖超时、回执、重复提交和账号不符。修改财务口径要覆盖缺值与零值。
2. 变更依赖需在新的 Windows 3.12 x64 虚拟环境验证哈希、`pip check`、许可证和实际安装。依赖文档与锁文件同步更新。
3. 新文件逐个加入 `release.py` 清单。执行后在 `dist/` 生成 ZIP 和 SHA-256 校验文件。再在空目录解压、安装并跑首条示例。初次建立公开仓库时可从干净解压目录开始。
4. 清单仅挡住未列出的文件和部分常见秘密格式。发布前人工检查已列入的配置、提示词、示例、链接、作者和许可。不要直接把运行目录或业务数据压缩上传。自定义数据目录要另行加入本地忽略规则。

README 的两份图片来自仅含教学示例的独立工作台。更新时先人工核对画面、来源和元数据，再更新 `release.py` 中 `DOC_MEDIA` 的 SHA-256。避免把个人工作台的账号、账本或原始运行库放入仓库。

贡献者请确认提交内容有权按项目 [MIT 许可证](LICENSE) 分发。涉及其他项目时注明来源、版本、所用内容和适用条款。
