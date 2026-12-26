# LLM Token Optimizer

A Claude skill that cuts token use without lowering answer quality. It has working rules for the
assistant and seven scripts that need only Python 3.9 or later.
PDF files also need `pip install pypdf`.

| Script | What it does |
|---|---|
| `skim.py` | Finds facts in a file or folder, outlines it with line numbers, or prints one function or section |
| `table.py` | Filters, counts and adds up rows of an Excel or CSV file |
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
| Four-question session | $0.063 | $0.059 | -6% |
| Failing test suite | $0.058 | $0.058 | -1% |
| Write docs from code | $0.074 | $0.076 | +3% |
| Long server log | $0.070 | $0.072 | +4% |
| Bug fix, argument parser | $0.063 | $0.074 | +16% |
| **All tasks** | **$0.672** | **$0.559** | **-17%** |

The 95% interval for the total is -27% to -8%. One baseline run read the whole handbook and cost four times
the usual amount. Without that run the total is -11%. With three runs per task, treat single rows as rough.

Most of the saving came from the hook's session rules: the outline or log step was needed in only 1 of 30
runs. Install the hook to get these results. See [benchmarks](benchmarks/README.md) for the method and raw data.

### Word, Excel and PDF files

Four questions about long documents that were not used while building the skill. All 84 runs were correct.

| Question | Sonnet 5.6, without | With | Change | Haiku 5.5, change |
|---|---|---|---|---|
| Three clauses in a PDF contract | $0.098 | $0.042 | -57% | -54% |
| Two decisions in Word meeting minutes | $0.047 | $0.031 | -33% | -45% |
| Two invoices in an Excel file | $0.037 | $0.033 | -13% | -25% |
| Two facts in PDF release notes | $0.054 | $0.037 | -32% | -57% |
| **All questions** | **$0.236** | **$0.143** | **-39%** | **-49%** |

These need the hook. With the skill alone, the same questions cost about 21% less on Sonnet and 14% less on Haiku.

### Long chats and calculations

| Test | Sonnet 5.6 | Haiku 5.5 |
|---|---|---|
| One chat with ten questions about documents and code | **-44%** | **-30%** |
| Adding up and comparing rows of a spreadsheet | 0% | -15% |

The chat was run twice per side on Sonnet and three times on Haiku. The skill keeps less text in the
conversation, and every later question pays for that text again. For calculations in a spreadsheet the skill alone, without the hook, costs slightly more.

## Compared with other skills

### another skill

another skill 5.1.0, installed as its Claude Code plugin. The seven tasks were new to both
tools: a bug fix, a long log, a code question, a real PDF and three "explain this" questions. Costs are against no skill.

| Test | This skill, Sonnet 5.6 | another skill plugin, Sonnet 5.6 | This skill, Haiku 5.5 | another skill plugin, Haiku 5.5 |
|---|---|---|---|---|
| Seven separate tasks | **-21%** | +9% | **-19%** | +9% |
| One chat with ten "explain this" questions | **-39%** | -23% | -20% | -21% |

another skill writes the shortest answers: 37% to 45% fewer output tokens on the seven tasks, against 24% to 35% here. Its rules and
its 22 skills cost more at the start of each session, so it pays off in long chats and not in short tasks.

**Not tested:** another skill's full program, which passes all Claude traffic through a local proxy to shrink what Claude reads.
Its authors report 42.9% lower cost on their own 32 tasks. That is a different and larger tool. See
[the benchmark notes](benchmarks/README.md#another skill) for a partial test of its engine and for the limits.

### Prompt-only skills

An earlier run of the first ten tasks above, with four setups and three runs each. All 120 runs were correct.

| Setup | Total cost | Compared with no skill |
|---|---|---|
| **This skill, with its hook** | **$0.550** | **-15%** |
| No skill | $0.645 | |
| another skill | $0.653 | about the same |
| An earlier rules-only skill | $0.670 | about the same |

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

```sh
python llm-token-optimizer/scripts/skim.py src/
python llm-token-optimizer/scripts/skim.py src/app.py --show main
python llm-token-optimizer/scripts/skim.py contract.pdf --find "notice|interest|liability"
python llm-token-optimizer/scripts/table.py sales.xlsx --where "Region=East" --sum Total --by Product
npm test 2>&1 | python llm-token-optimizer/scripts/compress.py - --as log
python llm-token-optimizer/scripts/compress.py notes.txt --level 2
python llm-token-optimizer/scripts/count_tokens.py src/ --price 3
```

## Automatic mode for Claude Code

The plugin turns this on. If you copied the folder to `~/.claude/skills/` instead, run:

```sh
python ~/.claude/skills/llm-token-optimizer/scripts/hook.py --install
```

This adds three hooks to `~/.claude/settings.json` after making a backup. Use `--project` to change only
the current project, and `--uninstall` to remove them. Start a new session afterwards.

- **Session start.** Adds five short working rules, about 150 tokens. If the project has Word, Excel, PowerPoint,
  PDF or Jupyter files, it also names them and says how to search them.
- **Files over 200 lines.** The first full read, or plain `cat`, returns an outline. Repeating it returns the file.
- **Build, test, install and log commands.** Output over 8,000 characters is shortened. Error and
  warning lines stay, and the full output is saved to a file. Diffs, `cat` and JSON are left alone.

Commands that exit with an error are not shortened. If the hook itself fails, the call goes ahead as
normal. Files outside the project, and files covered by a deny or ask rule for Read, are left to Claude
Code's own permission check. Files the hook saves are kept in `~/.cache/llm-token-optimizer` and removed
after a week.

Environment settings: `LLM_TOKEN_OPTIMIZER_OFF=1` turns it off. `LLM_TOKEN_OPTIMIZER_LINES` and
`LLM_TOKEN_OPTIMIZER_CHARS` change the two limits.

## See where tokens went

```sh
python ~/.claude/skills/llm-token-optimizer/scripts/audit.py --last 5
```

With the plugin, ask Claude "where did my tokens go?" instead.

Run it in a project folder. It reads Claude Code's transcripts on your machine and sends nothing anywhere.

## Develop

```sh
python -m unittest discover tests
rm -f llm-token-optimizer.skill && zip -rX llm-token-optimizer.skill llm-token-optimizer -x '*__pycache__*'
```

## License

[MIT](LICENSE)
