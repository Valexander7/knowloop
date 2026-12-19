# Knowloop 0.2.0

Try a correction, a repeat, and a regression in a temporary store. With uv installed, run

```sh
uvx --from https://github.com/Valexander7/knowloop/releases/download/v0.2.0/knowloop-0.2.0-py3-none-any.whl knowloop demo
```

- Use Unicode tags and search non-English notes. Matching now ignores the default area when comparing unrelated mistakes.
- Read `brief --json` and `repeats --json` from scripts.
- Review changes with `--dry-run`. Writes check for conflicts and attempt rollback if another file fails during promotion.
- Find unrelated notes faster by indexing words and tags during repeat checks.

## Upgrading from 0.1.0

The default Markdown format is unchanged. Back up your folder and run `knowloop check`. Custom stores need the original three header lines, distinct paths and unique IDs. Fix incomplete snippet markers before running `init --write-snippet`. Already closed items cannot be promoted again.

[Installation and examples](https://github.com/Valexander7/knowloop#install) · [Report a matching problem](https://github.com/Valexander7/knowloop/issues/new/choose)
