# LLM Token Optimizer

A Claude skill that cuts token use while aiming to keep answers just as good. It has working rules for the
assistant and eight scripts that need only Python 3.9 or later.
PDF files also need `pip install pypdf`.

Current version: **1.8.0**

| Script | What it does |
|---|---|
| `skim.py` | Finds facts in a file or folder, outlines it with line numbers, or prints one function or section |
| `table.py` | Filters, counts and adds up rows of an Excel or CSV file |
| `compress.py` | Shortens prose, logs and code comments, and reports the percentage saved |
| `count_tokens.py` | Estimates tokens and cost for a file or folder |
| `documents.py` | Gets the text out of Word, Excel, PowerPoint, PDF and Jupyter files, for the scripts above |
| `formats.py` | The same for LibreOffice, e-mail, e-books and RTF |
| `tidy.py` | Turns JSON records into a table with the same data |
| `hook.py` | Makes Claude Code apply `skim.py`, `compress.py` and `tidy.py` automatically |
| `audit.py` | Shows where the tokens went in a Claude Code session and what was avoidable |

## Results

Ten tasks, three runs each with and without the skill and its hook, on Claude Sonnet 5.6 in Claude Code.
Every run, on both sides, gave a correct result by automatic checks.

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

The 95% interval for the total is -27% to -8%. One baseline run read the whole handbook and cost four times
the usual amount. Without that run the total is -11%. With three runs per task, treat single rows as rough.

Most of the saving came from the hook's session rules: the outline or log step was needed in only 1 of 30
runs. Install the hook to get these results. See [benchmarks](benchmarks/README.md) for the method and raw data.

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

Since version 1.7 the scripts also read what Office keeps outside the plain text: automatic clause numbers, comments, chart values, slide
footers, hidden rows and columns, link addresses, and filled-in PDF form fields. When a search finds a row or paragraph, its comment comes with it.
On four questions about such details, the cost was 32% lower on Sonnet and 42% lower on Haiku than without the skill, and all answers were right.

Version 1.8 also reads LibreOffice files (`.odt`, `.ods`, `.odp`), e-mail (`.eml`), e-books (`.epub`) and `.rtf`. It marks crossed-out text, and it adds up
sheets with merged cells, decimal commas (1.240,50) and dates such as 13/06/2025 correctly. If it cannot tell whether 03/06/2025 is in March or June, it says so
instead of guessing. The old formats `.doc`, `.xls` and `.ppt` have to be saved in the new format first.

### Long chats and calculations

<!-- table: chats -->
| Test | Sonnet 5.6 | Haiku 5.5 |
|---|---|---|
| One chat with ten questions about documents and code | -44% | -30% |
| Adding up and comparing rows of a spreadsheet | 0% | -15% |
<!-- end -->

The chat was run twice per side on Sonnet and three times on Haiku. The skill keeps less text in the
conversation, and every later question pays for that text again. For calculations in a spreadsheet the skill alone, without the hook, costs slightly more.

### New tasks and connected apps

Costs are against no skill, with 95% intervals. The seven new tasks were not used while improving the skill. Three of the ten chat
questions were. The tables above were measured with earlier versions of the skill.
Answer quality was not perfect on every run: with the skill, one of 24 "explain this" answers (CORS, on Sonnet) left out one of the
four points the check looks for and scored 0.75. The same questions without the skill all scored 1.0. The checks look for facts, not style.
One row is a loss: on Sonnet, JSON printed by a command cost more, though the runs vary too much to be sure.

<!-- table: new -->
| Test | Sonnet 5.6 | Haiku 5.5 |
|---|---|---|
| Seven new tasks: a bug fix, a log, a code question, a real PDF and three "explain this" questions | -21% (-28% to -14%) | -19% (-24% to -15%) |
| One chat with ten "explain this" questions | -39% (-44% to -35%) | -20% (-26% to -13%) |
| A question about data from a connected app (MCP) | -38% (-39% to -37%) | -32% (-33% to -32%) |
| A question about JSON that a command prints | +12% (-6% to +33%) | -26% (-40% to -9%) |
| A code search that also hits bundled files | +1% (-4% to +4%) | +2% (-1% to +4%) |
<!-- end -->

Version 1.3 fixed errors and was checked on six log, search and app tasks: -19% (-24% to -14%) on Sonnet 5.6 and -10% (-16% to -3%) on Haiku 5.5. All answers were correct.

Version 1.4 groups search results and file lists. On two new tasks in a project with deep folders: -19% (-24% to -12%) on Sonnet 5.6 and -22% (-36% to -6%) on Haiku 5.5 against no skill.
Against version 1.3.2 it was -10% (-17% to -1%) on Sonnet 5.6 and +1% (-18% to +24%) on Haiku 5.5. All 48 answers were correct.

Version 1.5 no longer outlines files under about 6,000 tokens, because Claude mostly read those in full anyway. On three new tasks
about medium-sized source files: -29% (-34% to -24%) on Sonnet 5.6 and -24% (-30% to -19%) on Haiku 5.5 against no skill. All answers were correct.

## Install

**Claude Code.** This installs the skill and turns on its automatic mode. It needs version 2.1.275 or later, and Python 3.9 or later.

```
/plugin install llm-token-optimizer --marketplace Muzakkir26/llm-token-optimizer
```

**Claude app.** Upload `llm-token-optimizer.skill` in the Skills settings. The app has no automatic mode, so the savings above
do not apply to it.

Remove other token-saving skills first, so that two do not run at once.

Install `tiktoken` for closer token counts. Without it the scripts use a character-based estimate.

## Examples

On Windows, use `python` instead of `python3`.

```sh
python3 llm-token-optimizer/scripts/skim.py src/
python3 llm-token-optimizer/scripts/skim.py src/app.py --show main
python3 llm-token-optimizer/scripts/skim.py contract.pdf --find "notice|interest|liability"
python3 llm-token-optimizer/scripts/table.py sales.xlsx --where "Region=East" --sum Total --by Product
npm test 2>&1 | python3 llm-token-optimizer/scripts/compress.py - --as log
python3 llm-token-optimizer/scripts/compress.py notes.txt --level 2
python3 llm-token-optimizer/scripts/count_tokens.py src/ --price 3
```

## Automatic mode for Claude Code

The plugin turns this on. If you copied the folder to `~/.claude/skills/` instead, run:

```sh
python3 ~/.claude/skills/llm-token-optimizer/scripts/hook.py --install
```

This adds three hooks to `~/.claude/settings.json` after making a backup. Use `--project` to change only
the current project, and `--uninstall` to remove them. Start a new session afterwards.

- **Session start.** Adds five short working rules, about 150 tokens. If the project has Word, Excel, PowerPoint,
  PDF or Jupyter files, it also names them and says how to search them.
- **Long files, over 200 lines and about 6,000 tokens.** The first full read, or plain `cat` with or without line numbers, returns an outline. Repeating it returns the file.
- **Build, test, install and log commands.** Output over 8,000 characters is shortened. Runs of similar lines go first. If
  that is not enough, it keeps the start, the end, and lines that look like errors or warnings with the lines around them.
  A cause that uses none of the usual words can be cut, so the note says what was done and where the full output is.
  Diffs are left alone.
- **Data from connected apps and commands.** JSON over 3,000 characters becomes a table with every value kept. In searches,
  lines over 2,000 characters are cut to the text around every match. If some matches do not fit, the note says how many
  and where the full output is. If the matches cannot be found for certain,
  or not within two seconds, the line stays whole.
- **Search results and file lists.** When many lines start with the same file or folder, it is written once above them.
  Nothing is removed. This also works for Claude Code's own Grep and Glob.

Commands that exit with an error or are stopped are not shortened. If the hook itself fails, the call goes ahead as
normal. Files outside the project, and files covered by a deny or ask rule for Read, are left to Claude
Code's own permission check. Files the hook saves are kept in `~/.cache/llm-token-optimizer` and removed
after a week.

Environment settings: `LLM_TOKEN_OPTIMIZER_OFF=1` turns it off. `LLM_TOKEN_OPTIMIZER_LINES`,
`LLM_TOKEN_OPTIMIZER_TOKENS` and `LLM_TOKEN_OPTIMIZER_CHARS` change the limits.

## See where tokens went

```sh
python3 ~/.claude/skills/llm-token-optimizer/scripts/audit.py --last 5
```

With the plugin, ask Claude "where did my tokens go?" instead.

Run it in a project folder. It reads Claude Code's transcripts on your machine and sends nothing anywhere.

## Develop

```sh
python3 -m unittest discover tests
rm -f llm-token-optimizer.skill && zip -rX llm-token-optimizer.skill llm-token-optimizer -x '*__pycache__*'
```

## License

[MIT](LICENSE)
