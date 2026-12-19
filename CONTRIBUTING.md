# Contributing to Knowloop

A useful first contribution is a pair of corrections that should match but don't, or two that get grouped by mistake. Include the language, the expected result, and commands with invented text. Please keep private notes, credentials, and customer information out of issues and test fixtures.

## Run locally

```sh
git clone https://github.com/Valexander7/knowloop.git
cd knowloop
python -m unittest discover -s tests -v
```

To try the local CLI, create and activate a virtual environment, then run

```sh
python -m pip install -e .
knowloop demo
```

Use temporary directories in tests. To reproduce an issue manually, use a fresh directory outside your checkout with `knowloop --home PATH` on every command.

## Pull requests

1. Discuss format or major behavior changes in an issue first. Small fixes can go straight to a pull request.
2. Include a failing example and a passing control. For matching changes, cover both missed and unwanted alerts.
3. Keep Python 3.9 compatibility, standard-library runtime dependencies, plain Markdown and offline operation. Test previews and failure paths for writes.
4. Describe what you tested, your operating system and Python version, and any remaining limits. Disclose AI assistance and review the diff yourself.

CI runs the tests, installs the package, and exercises the CLI on Linux, macOS, and Windows.
