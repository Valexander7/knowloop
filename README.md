# Knowloop

[![CI](https://github.com/Valexander7/knowloop/actions/workflows/ci.yml/badge.svg)](https://github.com/Valexander7/knowloop/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Valexander7/knowloop)](https://github.com/Valexander7/knowloop/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**How many times have you told your AI agent to run the tests first?**

Knowloop remembers the correction in local Markdown. When it happens again, you decide whether to make it a rule. If a later correction matches that rule, Knowloop flags it for review.

Works with any agent that can run shell commands, or directly in your terminal. Requires Python 3.9+. Runs offline with the standard library and needs no account, API key, or background service.

## Try it without changing your notes

With [uv](https://docs.astral.sh/uv/) installed, run this one command on macOS, Linux, or Windows.

```sh
uvx --from https://github.com/Valexander7/knowloop/releases/download/v0.2.0/knowloop-0.2.0-py3-none-any.whl knowloop demo
```

The demo runs the real commands in a temporary folder and removes it afterward. Here's the short version.

| What you do | What Knowloop shows |
| --- | --- |
| Record a skipped test | A saved ID, no alert |
| Record another skipped test | `REPEAT (2x)` with both IDs |
| Approve the correction with `promote` | One active rule |
| Ask for a brief about pytest | `Run pytest before reporting a fix` |
| Record the same mistake again | `REGRESSION` with the rule ID |

Knowloop only sees what you or your agent record. It doesn't watch sessions, run your tests, or train a model. Matching uses tags and wording. Review suggestions for false matches.

## Install

Choose one command. The GitHub release includes the wheel, source archive, and checksums.

```sh
uv tool install https://github.com/Valexander7/knowloop/releases/download/v0.2.0/knowloop-0.2.0-py3-none-any.whl
```

Or with [pipx](https://pipx.pypa.io/)

```sh
pipx install https://github.com/Valexander7/knowloop/releases/download/v0.2.0/knowloop-0.2.0-py3-none-any.whl
```

You can also run `python -m pip install .` inside a virtual environment from a source checkout.

## Give your agent one useful memory

```sh
knowloop init
knowloop add --topic testing --q "How do we verify a fix?" --a "Run pytest -q and report the result."
knowloop brief "testing"
```

`init` prints a short instruction block you can review and paste into your agent's instructions. To install the block in a project, preview the destination first.

```sh
knowloop init --write-snippet AGENTS.md --dry-run
knowloop init --write-snippet AGENTS.md
```

Use `CLAUDE.md` instead if your agent reads that file. Repeating the command replaces the marked block. Review changes before committing shared instructions.

## Try a correction outside coding

```sh
knowloop miss --tag meeting-notes --what "Omitted owners in meeting notes" --correction "List an owner for each action"
knowloop miss --tag meeting-notes --what "Missing owners in the recap" --correction "List an owner for each action"
knowloop repeats
```

Review both entries. To make the correction a rule, replace `MISS_ID` with the first ID from your output.

```sh
knowloop promote MISS_ID --dry-run
knowloop promote MISS_ID
knowloop brief "meeting notes"
```

Promotion groups similar open corrections and saves a rule inside Knowloop. Only add `--target AGENTS.md --append` to the promotion command if you also want to edit that file. Use `drop MISS_ID` to dismiss an open correction instead.

## Command guide

| Goal | Command |
| --- | --- |
| Recall relevant notes | `knowloop brief "topic" --limit 5` |
| Replace a decision | `knowloop add --topic tests --q "Runner?" --a "pytest" --replaces DECISION_ID` |
| Track a possible habit | `knowloop candidate --tag recaps --pattern "Short recaps" --rule "Use three bullets"` |
| Defer a ready habit until it repeats | `knowloop snooze CANDIDATE_ID` |
| Read pending matches from a script | `knowloop repeats --json` returns a `notices` array with IDs, kind, tag, summary, count, target and rule ID |
| Read a brief from a script | `knowloop brief "topic" --json` returns a `lines` array |
| Inspect counts or validate existing files | `knowloop status` or `knowloop check` |

Use `knowloop COMMAND --help` for all options. Tags and topics can use Unicode, for example `配送` or `café`. Search is keyword based. Use consistent wording across sessions.

## Privacy and storage

- The default folder, `~/.knowloop/`, is shared across projects. For separate contexts set `KNOWLOOP_HOME` in the agent's environment, or pass `--home PATH` **before** every command. Keep private stores outside shared repositories.
- Decisions, misses, candidates, and promoted rules each have their own Markdown file. Edit `config.json` to change the defaults of two misses, three candidate sightings, and twelve brief lines. Map `files` only to dedicated Knowloop files with their original headers.
- The CLI makes no network calls. Your shell history, sync tools, or agent provider may see the text you give them. Leave out secrets and sensitive transcripts. Treat recalled notes as context and verify them before acting.
- Writes use a per-home lock, staged replacements and readback checks. A failed promotion attempts to restore earlier files. A power failure can still interrupt a multi-file edit. Keep your own backups. Uninstalling the tool leaves your notes in place.

## Help improve matching

Did Knowloop merge unrelated corrections or miss an obvious repeat? [Share a small example](https://github.com/Valexander7/knowloop/issues/new/choose) using invented data. Examples in your own language are welcome. See [Contributing](CONTRIBUTING.md) for the test setup and [the changelog](CHANGELOG.md) for upgrade notes.

Maintained by [Valexander7](https://github.com/Valexander7) · [MIT license](LICENSE)
