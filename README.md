# knowloop

[![CI](https://github.com/Valexander7/knowloop/actions/workflows/ci.yml/badge.svg)](https://github.com/Valexander7/knowloop/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A zero-dependency, plain-Markdown memory and self-improvement loop for AI coding agents (Claude Code, Codex, Antigravity, Cursor, and any CLI-capable agent).

Most AI memory tools dump raw transcripts into giant files until your agent gets slow and confused. **knowloop** stays quiet on one-offs, logs mistakes and habits locally in `~/.knowloop/`, only speaks up when something actually repeats, and alerts you when a promoted rule fails again.

## How the 3-stage loop works

1. **Stay quiet on one-offs:** Your agent logs durable decisions (`add`), mistakes (`miss`), and unproven patterns (`candidate`) into plain Markdown files in your home folder. First-time mistakes stay silent.
2. **Flag real repeats automatically:** When the same mistake happens twice (or a candidate pattern happens 3 times), `knowloop` flags it so your agent can ask one quick question at a natural pause: promote to a permanent rule, adjust, or drop.
3. **Catch rules that do not stick:** When you promote a repeat into a rule (`promote`), `knowloop` tracks it in `promoted.md`. If a future `miss` breaks that rule again, `knowloop` raises a `REGRESSION` alert so you can tighten the rule or turn it into an automated check or hook.

## 2-minute setup

Requires Python 3.9+ and zero third-party packages.

```bash
# Install directly from GitHub
pipx install git+https://github.com/Valexander7/knowloop.git
# or: uv tool install git+https://github.com/Valexander7/knowloop.git
# or from a local clone: pip install -e .

# Create ~/.knowloop/ and print the 6-line agent block
knowloop init

# Optional: install the block directly into your global CLAUDE.md or AGENTS.md
knowloop init --write-snippet ~/.claude/CLAUDE.md
```

Everything lives globally in `~/.knowloop/` by default (override with `--home` or `$KNOWLOOP_HOME`), so you never risk committing personal AI notes into a project repo:

- `~/.knowloop/decisions.md`: durable preferences and decisions
- `~/.knowloop/misses.md`: AI mistakes and user corrections
- `~/.knowloop/candidates.md`: unproven habits waiting to repeat
- `~/.knowloop/promoted.md`: promoted rules tracked for regressions
- `~/.knowloop/config.json`: thresholds and custom file paths

## Quick example

```bash
# 1. Save a lasting preference
knowloop add --topic "testing,python" \
  --q "Which test runner should be used?" \
  --a "Always run pytest -q before saying a fix is done"

# 2. Agent recalls compact context before acting (capped to 12 lines)
knowloop brief "fix python unit tests"

# 3. Log a mistake (1st time: quiet)
knowloop miss --tag skipped-tests --area backend \
  --what "Claimed bug was fixed without running pytest" \
  --correction "Run pytest -q before reporting completion"

# 4. Same mistake happens again (2nd time: REPEAT alert!)
knowloop miss --tag skipped-tests --area api \
  --what "Edited endpoint without running pytest" \
  --correction "Always run pytest before finishing"
# -> REPEAT (2x): Similar open misses [M-..., M-...] (tag: skipped-tests).
#    Ask the user: promote to a permanent rule, adjust, or drop.

# 5. Promote to a permanent rule (optionally append to AGENTS.md / CLAUDE.md)
knowloop promote M-20261218-01 \
  --rule "Always run pytest -q before claiming a fix is complete." \
  --target ~/.claude/CLAUDE.md --append

# 6. If that mistake ever happens again: REGRESSION alert!
knowloop miss --tag skipped-tests --area cli \
  --what "Forgot to run pytest before replying" \
  --correction "Add a pre-commit hook to run pytest"
# -> REGRESSION: Matches promoted rule R-20261218-01 ...
```

## Commands

- `knowloop init [--write-snippet PATH]`: set up `~/.knowloop/` and agent instructions
- `knowloop brief "<task>" [--limit N]`: compact recall of matching rules, decisions, and open misses
- `knowloop add --q ... --a ... --topic ... [--replaces ID | --once]`: save a decision
- `knowloop miss --tag ... --what ... --correction ... [--area ...]`: log a mistake and check for repeats or regressions
- `knowloop candidate --tag ... --pattern ... --rule ... [--owner ...]`: log or increment an unproven pattern
- `knowloop repeats`: list pending repeat clusters, ready candidates, and regressions
- `knowloop promote <M-id|K-id> [--rule ...] [--target PATH] [--append]`: promote to an active rule
- `knowloop drop <M-id|K-id>`: dismiss a miss or candidate
- `knowloop snooze <K-id>`: silence a ready candidate until it repeats again
- `knowloop status`: short summary of store counts
- `knowloop check`: validate every Markdown store file

Every write command supports `--dry-run`, backs up the file before editing, verifies the readback, and restores the backup if validation fails.

## Custom paths

Edit `~/.knowloop/config.json` to tune `miss_threshold` (default `2`), `candidate_threshold` (default `3`), `brief_limit` (default `12`), or point `files` at your own existing Markdown vault paths.

## License

MIT
