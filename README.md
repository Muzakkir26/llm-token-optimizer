# LLM Token Optimizer

This project holds one Claude skill, named `token-saver`. It cuts token use without lowering answer
quality, and has working rules for the assistant and six scripts that need only Python 3.9 or later.
PDF files also need `pip install pypdf`.

| Script | What it does |
|---|---|
| `skim.py` | Outlines a file with line numbers, maps a folder, or prints one function or section by name |
| `compress.py` | Shortens prose, logs and code comments, and reports the percentage saved |
| `count_tokens.py` | Estimates tokens and cost for a file or folder |
| `documents.py` | Gets the text out of Word, Excel, PowerPoint, PDF and Jupyter files, for the scripts above |
| `hook.py` | Makes Claude Code apply `skim.py` and `compress.py` automatically |
| `audit.py` | Shows where the tokens went in a Claude Code session and what was avoidable |

## Results

Ten tasks, three runs each with and without the skill and its hook, on Claude Sonnet 5.6 in Claude Code.
Every run, on both sides, gave a correct result by automatic checks.

| Task | Without | With | Change |
|---|---|---|---|
| Three facts from a long handbook | $0.089 | $0.041 | -54% |
| Question across many source files | $0.088 | $0.044 | -50% |
| Three facts from a long changelog | $0.048 | $0.036 | -24% |
| Bug fix, CSV module | $0.070 | $0.056 | -21% |
| Long build log | $0.049 | $0.044 | -11% |
| Four-question session | $0.181 | $0.175 | -3% |
| Failing test suite | $0.058 | $0.058 | -1% |
| Write docs from code | $0.074 | $0.076 | +3% |
| Long server log | $0.070 | $0.072 | +4% |
| Bug fix, argument parser | $0.063 | $0.074 | +16% |
| **All tasks** | **$0.790** | **$0.674** | **-15%** |

The 95% interval for the total is -23% to -7%. One baseline run read the whole handbook and cost four times
the usual amount. Without that run the total is -9%. With three runs per task, treat single rows as rough.

Most of the saving came from the hook's session rules: the outline or log step was needed in only 1 of 30
runs. Install the hook to get these results. See [benchmarks](benchmarks/README.md) for the method and raw data.

## Compared with other skills

A second, separate run of the same ten tasks, with four setups and three runs each. All 120 runs were correct.

| Setup | Total cost | Compared with no skill |
|---|---|---|
| **This skill, with its hook** | **$0.667** | **-12%** |
| No skill | $0.761 | |
| another skill | $0.765 | about the same |
| An earlier token-saver skill, rules only | $0.780 | about the same |

another skill shortens replies, and its author's tests measured reply length. This test measures the cost of
whole tasks, where replies are a small part. Larger projects such as another skill were not tested.

## Install

Upload `token-saver.skill` in the Skills settings of the Claude app, or copy the `token-saver`
folder to `~/.claude/skills/` for Claude Code. Remove any older skill named `token-saver` first.

For Claude Code, also turn on the automatic mode below. Claude does not always open a skill by itself, and the
results above were measured with that mode on.

Install `tiktoken` for closer token counts. Without it the scripts use a character-based estimate.

## Examples

```sh
python token-saver/scripts/skim.py src/
python token-saver/scripts/skim.py src/app.py --show main
npm test 2>&1 | python token-saver/scripts/compress.py - --as log
python token-saver/scripts/compress.py notes.txt --level 2
python token-saver/scripts/count_tokens.py src/ --price 3
```

## Automatic mode for Claude Code

```sh
python ~/.claude/skills/token-saver/scripts/hook.py --install
```

This adds three hooks to `~/.claude/settings.json` after making a backup. Use `--project` to change only
the current project, and `--uninstall` to remove them. Start a new session afterwards.

- **Session start.** Adds five short working rules, about 150 tokens. If the project has Word, Excel, PowerPoint,
  PDF or Jupyter files, it also says how to outline them.
- **Files over 200 lines.** The first full read, or plain `cat`, returns an outline. Repeating it returns the file.
- **Build, test, install and log commands.** Output over 8,000 characters is shortened. Error and
  warning lines stay, and the full output is saved to a file. Diffs, `cat` and JSON are left alone.

Commands that exit with an error are not shortened. If the hook itself fails, the call goes ahead as
normal. Files outside the project, and files covered by a deny or ask rule for Read, are left to Claude
Code's own permission check. Set `TOKEN_SAVER_OFF=1` to turn it off, or `TOKEN_SAVER_LINES` and `TOKEN_SAVER_CHARS` to
change the limits. Files the hook saves are kept in `~/.cache/token-saver` and removed after a week.

## See where tokens went

```sh
python ~/.claude/skills/token-saver/scripts/audit.py --last 5
```

Run it in a project folder. It reads Claude Code's transcripts on your machine and sends nothing anywhere.

## Develop

```sh
python -m unittest discover tests
rm -f token-saver.skill && zip -rX token-saver.skill token-saver -x '*__pycache__*'
```
