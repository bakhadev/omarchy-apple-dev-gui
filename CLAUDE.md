# Rules for working on this repository

The app must keep working after every change. The user runs it from this folder: `OmarchyAppleDevGUI.exe` loads the
`app.py` and `ogui/` next to it, so a broken edit breaks the app at its next start.

## Before a change
- Run `git status`. Uncommitted changes are the user's work: build on them; never discard, stash, reset or overwrite them.
- Commit, push, tag or release only when the user asks.

## After a change to `app.py` or `ogui/`
1. `python -m pytest -q` on Windows, and in WSL for the tests that need bash (`test_logtext` needs a display there).
2. Start the real window and look at it: it opens, Status fills in, nothing in the log is red. Tests do not build the UI.
3. Check that every button still fits, the Distribute, App log and Crash reports row at the bottom of Projects included.
4. A feature that was not run for real (only against stand-ins) is reported as such.

## Do not break the user's environment
- Never close or kill the user's running app or its WSL tasks; stop only processes you started.
- `~/omarchy-apple-dev` in WSL has local patches: no `git reset`, `checkout` or `pull` there without asking.
- No `pacman -Syu`, `wsl --shutdown`, `x86sim dev setup` or `x86sim dev repair` without asking: they can break the Swift
  toolchain, the shared iOS SDK in `~/.swiftpm`, or running tasks.
- Try builds on a copy of a project in `/tmp`, not in the user's project.
- Tokens, keys and links that carry them never go to the task log.

## Conventions
- Code, comments, UI text and docs are in English; `README.ru.md` is the Russian copy of `README.md`: update both, and
  `CHANGELOG.md`.
- Optional features stay optional: a missing one is a note in Status, never a red line, and blocks nothing else.
- A new `$REPO/...` script or flag goes into `ogui/compat.py`.
