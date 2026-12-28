# AI Media Studio: quick start

A media company one person can run. You set the direction and the budget and watch each cut. Ten roles do the rest: finding topics, checking facts, writing, reviewing, voicing, rendering, rehearsing distribution, bookkeeping and suggesting what to change. The dashboard and the videos are in Chinese.

**Status.** Local production and offline rehearsals are tested. Uploads to real platforms and real revenue are **not verified**. See the table in [docs/verification.md](docs/verification.md).

## Install

You need 64-bit Python 3.12 or newer and about 600 MB. FFmpeg, a GPU and accounts are not needed. Download and unzip `ai-media-studio-3.0.0.zip` from the [release page](https://github.com/liwenchao0615/ai-media-company/releases/latest), or clone the repository:

```
git clone https://github.com/liwenchao0615/ai-media-company.git ai-media-studio
cd ai-media-studio
python install.py
python mc.py demo
```

`demo` takes about a minute. It makes one 50-second vertical video from a bundled script, starting from an empty folder, and rehearses three platforms on this computer. It uses no model, account or network. To see it in the dashboard, run `python mc.py serve --demo --open`.

To use it as a Claude Code skill from anywhere, run `python install.py --as-skill`.

## Make your own video

```
python mc.py serve --open
python mc.py collect
python mc.py start technology
python mc.py run
```

Who writes the script:

- **Your AI assistant (default).** Open this folder in Claude Code and ask it to finish the pending writing tasks. It uses `mc.py tasks` and `mc.py answer`.
- **Claude API.** Put `ANTHROPIC_API_KEY` in `.env`. Every call reserves budget first and stops at your limit.
- **A local or OpenAI-compatible model.** Set `LLM_BASE_URL` and `LLM_MODEL`.

Nothing is rendered until every number traces to a source sentence or a formula. Nothing is distributed until you approve the finished cut.

## Publishing

The default is a rehearsal against a stand-in server on 127.0.0.1. A real upload needs all three of these: `PUBLISH_MODE=live` in `.env`, an account you connected yourself, and your approval of that video for that platform and visibility. Setup steps are in [docs/accounts.md](docs/accounts.md) (Chinese).

## Tests

```
python mc.py test
```

Developed and tested on Windows 11 with Python 3.12. The CI file covers Windows, Linux and macOS, but it has not run yet, so Linux and macOS are unverified.

## Version 2.0.0

3.0.0 is a rewrite. Data from 2.0.0 cannot be imported. That version stays available at [v2.0.0](https://github.com/liwenchao0615/ai-media-company/releases/tag/v2.0.0).

## License

MIT. Dependencies, the voice model and the font have their own licenses: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
