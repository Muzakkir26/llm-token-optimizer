# LLM Token Optimizer

[![tests](https://github.com/Muzakkir26/llm-token-optimizer/actions/workflows/tests.yml/badge.svg)](https://github.com/Muzakkir26/llm-token-optimizer/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Claude Code with fewer tokens, aiming to keep answers just as good. It searches documents instead of loading them, outlines long files, and shortens
build logs, search results and JSON before they fill the conversation. Everything runs on your machine, with Python 3.9 or later.

Current version: **1.9.0** ([changes](CHANGELOG.md))

```
/plugin install llm-token-optimizer --marketplace Muzakkir26/llm-token-optimizer
```

## What it saves

Cost per task against the same task without the skill, with 95% intervals:

| Tasks | Sonnet 5.6 | Haiku 5.5 | Measured with |
|---|---|---|---|
| Ten coding, log and document tasks | -17% (-19% to -15%) | -15% (-21% to -9%) | 1.7 |
| The same ten tasks | not measured | -9% (-16% to -2%) | 1.8 |
| Four questions about long PDF, Word and Excel files | -39% (-41% to -37%) | -48% (-53% to -44%) | an early version, 1.7 |
| One chat with ten questions about documents and code | -44% | -30% | an early version |

It helps most with documents and long chats, and little with short tasks: a few cost more than without it. Versions 1.8.1 and
1.9.0 fix errors and speed and have not been measured. [All results, including the losses](#all-results), the [method and the raw data](benchmarks/README.md) are public.

## What it looks like

A build that printed 900 lines reaches the model as this, and the full output stays on disk:

```
[llm-token-optimizer: 900 lines shortened to 3. Runs of similar lines were cut, ... Full output: ~/.cache/llm-token-optimizer/output/3f2a….log]
compiling module 0 of 900 ok
[... 898 similar lines]
compiling module 899 of 900 ok
```

A question about a spreadsheet does not need the spreadsheet:

```
$ python3 table.py sales.csv --sum Total
3 of 3 rows match
left out: 3 total or subtotal rows (East Total, West Total, Grand Total)
Total = 600 | rows 3 | average 200 | lowest 100 | highest 300
```

## Install

**Claude Code**, version 2.1.275 or later. The command above installs the skill and turns on its automatic mode. For PDF files, also run `pip install pypdf`.

**Claude app.** Upload `llm-token-optimizer.skill` in the Skills settings. The app has no automatic mode, so the savings above do not apply to it.

**By hand.** Copy the `llm-token-optimizer` folder to `~/.claude/skills/`, then run:

```sh
python3 ~/.claude/skills/llm-token-optimizer/scripts/hook.py --install
```

This adds three hooks to `~/.claude/settings.json` after making a backup. Use `--project` for the current project only, and `--uninstall` to
remove them. It works with and without Git Bash on Windows. Start a new session afterwards. **When you update, run `--install` again**, because the list of watched tools can change.

Remove other token-saving skills first, so that two do not run at once.

## Automatic mode

| When | What happens |
|---|---|
| A session starts | Five short working rules are added, about 150 tokens. If the project has documents, it also says how to search them |
| A file over 200 lines and about 6,000 tokens is read in full, or printed with `cat` or `Get-Content` | An outline with line numbers is shown. Asking again gives the file |
| A build, test, install or log command prints over 8,000 characters | Similar lines are cut first. If that is not enough, it keeps the start, the end, and lines that look like trouble with the lines around them |
| A `git diff`, `show` or `log` holds lock files or minified files | They are named with their number of lines, but not printed. All other changes are shown in full. Naming the file in the command shows it |
| A command or a connected app returns JSON over 3,000 characters | It becomes a table with every value kept |
| A search hits lines over 2,000 characters | They are cut to the text around every match. If some do not fit, it says how many |
| Search results or file lists repeat long paths | Each path is written once. Nothing is removed |

It works with the Bash and PowerShell tools, Grep, Glob and connected apps. Cutting long search lines works in Bash only.
A cause that uses none of the usual words can be cut from a log, so the note always says what was done and where the full output is.

Commands that exit with an error or are stopped are not shortened: Claude Code does not let a hook replace that output. If the hook itself fails, the call goes ahead as
normal. Files outside the project, and files covered by a deny or ask rule for Read, are left to Claude
Code's own permission check. Files the hook saves are kept in `~/.cache/llm-token-optimizer` and removed
after a week.

Environment settings: `LLM_TOKEN_OPTIMIZER_OFF=1` turns it off. `LLM_TOKEN_OPTIMIZER_LINES`,
`LLM_TOKEN_OPTIMIZER_TOKENS` and `LLM_TOKEN_OPTIMIZER_CHARS` change the limits.

## The scripts

| Script | What it does |
|---|---|
| `skim.py` | Finds facts in a file or folder, outlines it with line numbers, or prints one function or section |
| `table.py` | Filters, counts and adds up rows of an Excel or CSV file |
| `compress.py` | Shortens prose, logs and code comments, and reports the percentage saved |
| `tidy.py` | Turns JSON records into a table with the same data |
| `count_tokens.py` | Estimates tokens and cost for a file or folder |
| `audit.py` | Shows where the tokens went in a Claude Code session and what was avoidable |
| `hook.py` | The automatic mode. Its parts are in the files that start with `hook_` |
| `documents.py`, `formats.py` | Get the text out of documents, for the scripts above |

On Windows, use `python` instead of `python3`.

```sh
cd llm-token-optimizer/scripts
python3 skim.py src/app.py --show main
python3 skim.py contract.pdf --find "notice|interest|liability"
python3 table.py sales.xlsx --where "Region=East" --sum Total --by Product
python3 count_tokens.py src/ --model sonnet
python3 audit.py --last 5          # run it in a project folder
set -o pipefail; npm test 2>&1 | python3 compress.py - --as log
```

Token counts are estimates. Install `tiktoken` for closer ones. Prices are those of December 2026, so pass `--price` for a real budget.

### Documents

It reads `.docx`, `.xlsx`, `.pptx`, `.pdf`, `.ipynb`, `.odt`, `.ods`, `.odp`, `.eml`, `.epub` and `.rtf`. Save `.doc`, `.xls` and `.ppt` in the new format first.

- It includes what is easy to miss: automatic clause numbers, comments, chart values, footers, hidden rows, crossed-out text and filled-in form fields.
- Sums handle merged cells, subtotal rows, `1,240.50`, `1.240,50` and `1,00,000`, and dates such as 13/06/2025.
- If it cannot tell whether 03/06/2025 is in March or June, or whether a row is a total, it says so instead of guessing.
- Pictures and scanned pages have no text to read.

## All results

<details>
<summary>Tables for every set of tasks</summary>

These were measured with earlier versions. With few runs per task, treat single rows as rough.

### Ten tasks, Sonnet 5.6, first version

Three runs each with and without the skill and its hook. Every answer on both sides was correct by automatic checks.

<!-- table: first -->
| Task | Without | With | Change |
|---|---|---|---|
| Three facts from a long handbook | $0.089 | $0.041 | -54% |
| Question across many source files | $0.088 | $0.044 | -50% |
| Three facts from a long changelog | $0.048 | $0.036 | -24% |
| Bug fix, CSV module | $0.070 | $0.056 | -21% |
| Long build log | $0.049 | $0.044 | -11% |
| Four-question session | $0.063 | $0.059 | -6% |
| Failing test suite | $0.058 | $0.058 | -1% |
| Write docs from code | $0.074 | $0.076 | +3% |
| Long server log | $0.070 | $0.072 | +4% |
| Bug fix, argument parser | $0.063 | $0.074 | +16% |
| **All tasks** | **$0.672** | **$0.559** | **-17%** |
<!-- end -->

The 95% interval for the total is -27% to -8%. One baseline run read the whole handbook and cost four times the usual amount. Without
that run the total is -11%. Most of the saving came from the hook's session rules: the outline or log step was needed in only 1 of 30 runs.

### Word, Excel and PDF files

Four questions about long documents that were not used while building the skill. All 84 runs were correct.

<!-- table: documents -->
| Question | Sonnet 5.6, without | With | Change | Haiku 5.5, change |
|---|---|---|---|---|
| Three clauses in a PDF contract | $0.098 | $0.042 | -57% | -54% |
| Two decisions in Word meeting minutes | $0.047 | $0.031 | -33% | -45% |
| Two invoices in an Excel file | $0.037 | $0.033 | -13% | -26% |
| Two facts in PDF release notes | $0.054 | $0.037 | -32% | -57% |
| **All questions** | **$0.236** | **$0.143** | **-39%** | **-49%** |
<!-- end -->

These need the hook. With the skill alone, the same questions cost about 21% less on Sonnet and 14% less on Haiku.

### Long chats and calculations

<!-- table: chats -->
| Test | Sonnet 5.6 | Haiku 5.5 |
|---|---|---|
| One chat with ten questions about documents and code | -44% | -30% |
| Adding up and comparing rows of a spreadsheet | 0% | -15% |
<!-- end -->

The chat was run twice per side on Sonnet and three times on Haiku. For calculations in a spreadsheet the skill alone, without the hook, costs slightly more.

### New tasks and connected apps

<!-- table: new -->
| Test | Sonnet 5.6 | Haiku 5.5 |
|---|---|---|
| Seven new tasks: a bug fix, a log, a code question, a real PDF and three "explain this" questions | -21% (-28% to -14%) | -19% (-24% to -15%) |
| One chat with ten "explain this" questions | -39% (-44% to -35%) | -20% (-26% to -13%) |
| A question about data from a connected app (MCP) | -38% (-39% to -37%) | -32% (-33% to -32%) |
| A question about JSON that a command prints | +12% (-6% to +33%) | -26% (-40% to -9%) |
| A code search that also hits bundled files | +1% (-4% to +4%) | +2% (-1% to +4%) |
<!-- end -->

The seven new tasks were not used while improving the skill. Three of the ten chat questions were. One of 24 "explain this" answers with the
skill left out one of four expected points and scored 0.75. Without the skill they all scored 1.0. The checks look for facts, not style.

</details>

## Contribute

See [CONTRIBUTING.md](CONTRIBUTING.md). A small file that gives a wrong result is the most useful thing you can send. Security: [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
