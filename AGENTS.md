# Agent notes

This is Allan's fork (`flyingwookiee/golf-p-positions`) of upstream `BigSwingTempo/golf-p-positions`. Open PRs against this fork's `main` only. Never open or push PRs to the upstream repository.

Before a PR, from a clean checkout, run `python -m pip install -r requirements.txt` and then `python -m unittest discover -s tests -v`. `.github/workflows/checks.yml` runs that install and test on pull requests. There is no typecheck or lint command.

Never commit secrets, API keys, tokens, or `.env` files.

Pillow is not installed until that pip command. If pip cannot write system site-packages, it installs to the user site; run the tests with the same `python`. `skills/golf-p-positions/scripts/swing.py` is not an importable package. Its `prepare` command needs `ffmpeg` and `ffprobe` on PATH; the unit tests do not run it.
