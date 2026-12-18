"""Initialize ~/.knowloop/ and generate or install the agent instruction snippet."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .store import DEFAULT_CONFIG, StoreConfig, header_text

SNIPPET_START = "<!-- knowloop:start -->"
SNIPPET_END = "<!-- knowloop:end -->"

AGENT_SNIPPET = f"""{SNIPPET_START}
## Memory and Self-Improvement (knowloop)
- Before non-trivial decisions, edits, or messages, run `knowloop brief "<task>"` and follow matching rules or decisions.
- When the user states a lasting preference or decision, save it with `knowloop add`.
- When the user corrects a mistake, log it quietly with `knowloop miss`; park unproven patterns with `knowloop candidate`.
- Stay quiet on one-offs. Only when `knowloop` prints `REPEAT` or `REGRESSION`, ask one short question at a natural pause: promote to a permanent rule (`knowloop promote`), adjust, or drop (`knowloop drop`).
{SNIPPET_END}"""


def run_init(cfg: StoreConfig, write_snippet_to: Optional[str] = None, dry_run: bool = False) -> list[str]:
    messages: list[str] = []
    if not dry_run:
        cfg.home.mkdir(parents=True, exist_ok=True)

    cfg_path = cfg.home / "config.json"
    if not cfg_path.exists():
        if dry_run:
            messages.append(f"[dry-run] Would create {cfg_path}")
        else:
            cfg_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
            messages.append(f"Created {cfg_path}")

    for kind in ("decisions", "misses", "candidates", "promoted"):
        path = cfg.path_for(kind)
        if not path.exists():
            if dry_run:
                messages.append(f"[dry-run] Would create {path}")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(header_text(kind), encoding="utf-8")
                messages.append(f"Created {path}")

    if write_snippet_to:
        target = Path(write_snippet_to).expanduser().resolve()
        existing = target.read_text(encoding="utf-8") if target.exists() else ""
        if SNIPPET_START in existing and SNIPPET_END in existing:
            before = existing.split(SNIPPET_START, 1)[0]
            after = existing.split(SNIPPET_END, 1)[1]
            updated = before + AGENT_SNIPPET + after
            action = "Updated"
        else:
            sep = "\n\n" if existing and not existing.endswith("\n\n") else ("\n" if existing and not existing.endswith("\n") else "")
            updated = existing + sep + AGENT_SNIPPET + "\n"
            action = "Added snippet to"

        if dry_run:
            messages.append(f"[dry-run] Would update {target}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(updated, encoding="utf-8")
            messages.append(f"{action} {target}")

    return messages
