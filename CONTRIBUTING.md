# Contributing to knowloop

Thanks for your interest in improving `knowloop`!

## Guiding principles

- Keep `knowloop` zero-dependency (Python 3.9+ standard library only).
- Keep all stored data in plain, human-readable Markdown.
- Every write must stay safe (backup, readback verification, and `--dry-run` support).

## Local development

```bash
git clone https://github.com/Valexander7/knowloop.git
cd knowloop
python3 -m unittest discover -s tests -v
```

## Pull requests

- Open an issue first for larger behavior or file-format changes.
- Add or update unit tests in `tests/test_knowloop.py` for any bug fix or new feature.
- Keep diffs focused and readable.
