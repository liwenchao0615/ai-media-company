# AI Media Company

[Download v2.0.0 ZIP for Windows](https://github.com/liwenchao0615/ai-media-company/releases/download/v2.0.0/ai-media-company-2.0.0.zip) · [Release notes and SHA-256](https://github.com/liwenchao0615/ai-media-company/releases/tag/v2.0.0) · [中文使用说明](README.md) · [Agent Skill](SKILL.md)

A local Chinese-language editorial studio and agent skill for three channels covering entertainment, basketball and technology. An editor checks sources and approves each original production. The program renders a vertical MP4, cover, subtitles and three platform-specific rehearsal records.

![Silent, accelerated preview of the three locally rendered videos](docs/images/showcase.gif)

The three bundled storyboards produced 22.8, 24.0 and 22.8 seconds of video in a clean Windows workspace. All three MP4s passed full decoding and audio checks. Find `video.mp4`, `cover.jpg`, `captions.srt` and `posts.json` in `data/<work-id>/`. Each video has local previews for YouTube, TikTok and X. No social accounts or paid models are needed for this run.

## Windows quick start

Use 64-bit Windows with 64-bit CPython 3.12, a Simplified Chinese desktop SAPI voice, a Chinese font such as Microsoft YaHei and Segoe UI. The first install needs internet access. Unzip the entire folder into a short, writable local path.

- For Codex, run `Install-Skill.cmd`. This copies only the distribution files to `%USERPROFILE%\.agents\skills\ai-media-company`, installs there and opens the dashboard. Existing installations are preserved. Start a fresh Codex session and ask “Use $ai-media-company to create a local technology sample. Do not upload.”
- For the dashboard alone, run `Install.cmd` in the extracted folder. Use `Start.cmd` from the selected installation for future sessions. Keep the console open. Stop with Ctrl+C.
- At [the local dashboard](http://127.0.0.1:8797/), choose `一键试跑示例` to make a sample. Open `作品库` for playback and `发布中心` for previews. Sample scripts are bundled. No model or platform credentials are needed for a sample.

Alternatively, use PowerShell from the project directory.

```powershell
python bootstrap.py
$p = '.\.venv\Scripts\python.exe'
& $p selftest.py --render
& $p cli.py demo --category 科技
& $p cli.py list
& $p studio.py --open
```

For original content, enter a storyboard or install the optional local Qwen model with `Install-Model.cmd` (about 1.12 GB of weights). Review the evidence, rights and each scene before approval. The model can make factual mistakes. To back up, stop the app and copy the complete `data/` directory. Keep credentials outside the project.

The default workflow never uploads. Connected X, TikTok, paid models, live publishing and earnings require separate verification. The Windows renderer depends on SAPI. Other systems have not been tested. See the [Chinese manual](README.md), [source notes](THIRD_PARTY_NOTICES.md), [license](LICENSE) and [platform guide](docs/PLATFORMS.md).
