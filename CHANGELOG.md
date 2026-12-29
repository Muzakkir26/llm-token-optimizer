# Changes

## 1.9.0 (2026-12-29)

If you installed the hook by hand, run `hook.py --install` again after updating.

**Faster**

- The hook keeps its scripts compiled and loads only the parts an event needs.
- On Windows, the plugin no longer tries the Microsoft Store link for `python3` first.

**Fixed**

- On Windows without Git Bash, the hook did not run, because its command was not valid in PowerShell.
- The Python settings and packages of a project can no longer change how the hook runs.
- On Windows, the hook could show the outline of a file that a rule such as `Read(//c/Users/me/secret/**)` blocks. It now follows such rules.
- Failed tests marked only with ✕, ✗, × or `not ok` could be cut from a log. They now stay.
- The hook stopped with an error if `LLM_TOKEN_OPTIMIZER_SECONDS` was not a number.
- An outline was lost if another session removed the same old file at that moment.
- `count_tokens.py --model haiku` says that prompts over 100,000 tokens cost more.
- `audit.py` uses `tiktoken` if it is installed. It said that it was missing.
- More build commands are recognised, such as `npm t`, `npm --prefix app test`, `yarn workspace web test`, `./mvnw` and `.venv/bin/pytest`.

**Other**

- The hook is split into small files, and `python tests/run.py` runs the tests several at a time.
- A tag such as `v1.9.0` publishes a release with the `.skill` file.
- The benchmark has a `rules` setup, which shows how much the session rules save without the rest of the hook.

## 1.8.1 (2026-12-27)

If you installed the hook by hand, run `hook.py --install` again after updating.

**Wrong or missing results, fixed**

- `table.py` added up named subtotals such as "East Total" and "Total 2025". It now leaves them out and names them. If a row only might be a total, it says so.
- `table.py` read `0,125` as 125. In files separated by semicolons it now also warns about numbers such as `1,234`.
- `table.py` treated the code `007` as 7.
- `table.py` left out `1,00,000`, `₹500` and `Rs. 500`.
- HTML e-mails without `</head>` came out empty.
- Text moved in Word with tracked changes was given twice.
- The search example in `SKILL.md` found nothing when copied as it was written. `skim.py` now also accepts `a\|b`.
- `skim.py` left out definitions inside a Python `match`.

**More savings**

- The hook works with PowerShell, including `Get-Content`.
- Lock files and minified files in a `git diff`, `show` or `log` are named but not printed.
- Progress bars that redraw one line are cut to their last state.
- More build and test commands are recognised, among them Gradle, Composer, Poetry, PHPUnit, RSpec, Turbo, Nx, Flutter and Deno.

**Other**

- The hook starts about twice as fast when there is nothing to shorten.
- A command that failed inside a pipe is left whole, if Claude Code says so.
- `skim.py --find` stops after 45 seconds if a pattern would never end.
- `tidy.py` reads UTF-16 and gives a plain error for a missing file.
- `count_tokens.py --model` knows the prices of opus, sonnet, haiku and fable.

## 1.8.0 (2026-12-27)

- Reads LibreOffice, e-mail, e-books and RTF, and marks crossed-out text.
- Adds up sheets with merged cells, decimal commas and day-first dates correctly. Version 1.6.1 gave wrong totals for merged cells.

## 1.7.0 (2026-12-27)

- Reads automatic clause numbers, comments, chart values, hidden rows, link addresses and PDF form fields.

## 1.6 and 1.6.1 (2026-12-27)

- Shows every match on long lines, reads Word headers and footers, and limits the time for slow searches.

## 1.5 (2026-12-27)

Version 1.5 no longer outlines files under about 6,000 tokens, because Claude mostly read those in full anyway. On three new tasks
about medium-sized source files: -29% (-34% to -24%) on Sonnet 5.6 and -24% (-30% to -19%) on Haiku 5.5 against no skill. All answers were correct.

## 1.4 (2026-12-27)

Version 1.4 groups search results and file lists. On two new tasks in a project with deep folders: -19% (-24% to -12%) on Sonnet 5.6 and -22% (-36% to -6%) on Haiku 5.5 against no skill.
Against version 1.3.2 it was -10% (-17% to -1%) on Sonnet 5.6 and +1% (-18% to +24%) on Haiku 5.5. All 48 answers were correct.

## 1.3 (2026-12-26)

Version 1.3 fixed errors and was checked on six log, search and app tasks: -19% (-24% to -14%) on Sonnet 5.6 and -10% (-16% to -3%) on Haiku 5.5. All answers were correct.

## Earlier (2026-12-26)

- First version, the hook, the session audit, document reading, and tables for data from connected apps.
