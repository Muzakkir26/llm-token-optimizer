# Benchmark

`results.csv` holds all 60 runs. Costs are the ones Claude Code reported.

- **Setup.** Claude Sonnet 5.6, Claude Code 2.1.358, a new folder for each run, random order, no other plugins or
  connectors. The "with" side had the skill in `.claude/skills` and the hook installed.
- **Prompts.** Plain task requests. None mentions tokens or the skill.
- **Grading.** Bug fixes are compared with the original module on many inputs. Answers are checked for the
  required facts. The checks do not judge style or how pleasant a reply is to read.
- **Fairness.** The hook was tuned on a separate bug-fix task, then frozen. The build-log folder was also used once to
  check that the hook worked. Nothing was changed after seeing these results.
- **Version.** Both sets of runs used the skill as it was at commit 682af14, before it could read documents and before
  the hook checked permission rules. Document files were not
  part of it.
- **Second model.** On Haiku 5.5 the same ten tasks, four runs per side, cost 6% less with the skill (95% interval -13% to +1%).
- **Limits.** Few runs per task, short tasks.

## Second set

`comparison.csv` holds a second set of 90 runs, made later with the same skill version and the same tasks. This skill cost 15%
less than no skill (95% interval -18% to -11%). An earlier skill made only of written rules, put in `CLAUDE.md`, showed no
clear change (-7% to +19%).

## Documents

`documents.csv` holds 84 runs on four made-up or converted files of about 680 to 2,300 lines, with search terms and answers
fixed before the runs. An earlier round of questions gave -6% on Sonnet and -38% on Haiku. It led to two fixes, shorter
outlines and section titles in PDF results, so new files and questions were written for the final round shown here.
95% intervals: Sonnet with the hook -41% to -37%, Haiku with the hook -54% to -44%, Haiku with the skill only
-27% to +2%. The files are clean text, so expect less from scans and complex layouts.

## Long chats and calculations

`more.csv` holds these runs. In the ten-question chat all 50 answers with the skill were correct, and 49 of 50 without it.
All 48 calculation answers were correct. An earlier round had one wrong answer with the skill, 219 instead of 819, because
`table.py` cut a long list of groups without saying so clearly. It now says so first, prints the overall total, and
understands months. The round shown here used new questions. The skill-only document runs were made separately from the runs
they are compared with.

**Correction.** The four-question session was first published with costs that were too high on both sides, because a resumed
session reports a running total and the script added those up. The tables and files now use the right figures.

## New tasks

`new-tasks.csv` holds these runs.

- **Seven new tasks.** Sonnet, 3 runs per task: -21% (95% interval -28% to -14%). Haiku, 5 runs per task: -19% (-24% to -15%).
  All bug fix, log, code and PDF answers were right. One of 24 "explain this" answers with the skill left out one of four
  expected points.
- **Ten-question chat.** Two runs per side on Sonnet, four on Haiku. All answers had the expected point.
- **App data.** Version 1.2 turns JSON records into a table with the same data. A question about 80 deals from a test MCP
  server cost 38% less on Sonnet and 32% less on Haiku. The table took 73% fewer characters. JSON printed by a
  command cost 12% more on Sonnet (-6% to +33%) and 26% less on Haiku (-40% to -9%). Claude mostly filtered that output itself, so
  the table was rarely used. Searches that hit bundled files showed no clear change (+1% and +2%).
- **Limits.** The author of this skill chose the tasks. The older tables in this folder were measured before versions 1.1 and 1.2.

## Version 1.3

`version-1.3.csv` holds 96 runs made after the error fixes in version 1.3, on the six log, search and app tasks those fixes touch.
They check that the savings survived. They are not a new measure of the whole skill, and all of these tasks had been used before.
Single tasks vary a lot. On Haiku the change ran from -33% (connected app) to +8.6% (long build log) and +8.0% (search with
bundled files). On Sonnet it ran from -37% (connected app) to +3.0% (search with bundled files). The JSON answers were graded
again later with a check that also covers the totals, and all were right.

## Version 1.4

`version-1.4.csv` holds 48 runs on two new tasks in a made-up project of 113 files in deep folders: which callers use a function
wrongly, and which services and classes have no tests. Sonnet had 3 runs per side and Haiku 5, against no skill and against
version 1.3.2. The intervals are in the main README. On Sonnet the grouping saved more. On Haiku it made no clear
difference to version 1.3.2: the file question got cheaper and the search question dearer, and single runs vary a lot. The task was
made to suit the new feature, with long paths and many matches. In small projects with short paths it is rarely used.

## Version 1.5

`version-1.5.csv` holds 129 runs. In earlier runs the outline of a 4,600-token file was followed by a full read in 10 of 13 cases, so it
only added a turn. For files over 6,000 tokens that happened in 1 of 21. These runs compare a limit of 1,500 tokens (version 1.4),
6,000 (now used) and, on Haiku, 12,000.

- **Three new tasks** (`SET=medium`) on source files of about 4,600 and 8,000 tokens. The limit made no clear difference, because Claude
  mostly searched first. On Sonnet no outline was shown at all. The figures against no skill are in the main README.
- **"Write docs from code"** (`overview`), an older task that needs most of a 4,600-token file. On Haiku the old limit cost 12% more
  than no skill and the new one 4% less. On Sonnet no outline was shown and the costs are within the usual spread.

## Version 1.7

`version-1.7.csv` holds 450 runs, all made on one day, of no skill, version 1.6.1 and version 1.7. They cost $8.48. Change in cost, with 95% intervals:

| Tasks | Model | Runs per side and task | 1.7 against no skill | 1.7 against 1.6.1 |
|---|---|---|---|---|
| The first ten | Sonnet 5.6 | 3 | -17% (-19% to -15%) | -3% (-7% to 0%) |
| The first ten | Haiku 5.5 | 6 | -15% (-21% to -9%) | -3% (-7% to +1%) |
| Four details in Office files | Sonnet 5.6 | 3 | -32% (-35% to -28%) | -29% (-33% to -25%) |
| Four details in Office files | Haiku 5.5 | 5 or 6 | -42% (-46% to -37%) | -27% (-32% to -22%) |
| Four long documents | Haiku 5.5 | 4 | -48% (-53% to -44%) | +2% (-6% to +10%) |

- **The first ten** were used while building the skill. No answer of version 1.7 lost a point. Version 1.6.1 lost points in 2 of its 60 runs on Haiku.
  In one of them it explained a bug fix without making it, so the rules now say to finish the task. The bug fix in the argument parser, the task
  where the skill did worst, went from +16% to +3% on Sonnet. That is within the usual spread.
- **Four details** (`SET=details`) are new tasks, made to test what version 1.7 adds: automatic clause numbers, a comment on a cell, hidden rows and the
  values in a chart. They favour this version.
- **A wrong answer that these runs found.** Asked for a price and anything to know about it, Haiku missed the cell comment "Only until 30 June" in all
  5 runs with version 1.6.1, and in all 5 with a first try of version 1.7. Without the skill it found it every time. A search showed the row but not
  its comment. Now it shows both, and all 6 runs were right. The failed runs are in the file as `1.7 first try`.
- The first ten were measured before that last correction, which changed only how documents are read.

## Version 1.8

`version-1.8.csv` holds 136 runs on ordinary files that a careless reader gets wrong (`SET=everyday`): a cost sheet with merged cells, a payment list with
day-first dates and decimal commas, a contract with crossed-out amounts, and a LibreOffice file. They were made to test what this version adds, so they favour it.

| Tasks | Model | Runs per side and task | 1.8 against no skill | 1.6.1 against no skill |
|---|---|---|---|---|
| Four everyday files | Sonnet 5.6 | 3 | -16% (-20% to -12%) | -2% (-5% to +1%) |
| Four everyday files | Haiku 5.5 | 5 | -28% (-33% to -23%) | -9% (-15% to -3%) |
| The first ten | Haiku 5.5 | 4 | -9% (-16% to -2%) | -12% (-19% to -6%) |

- **A wrong total in version 1.6.1.** Excel stores a merged cell once, on its first row, and `table.py` counted only that row. Asked for the total of a
  department, Haiku gave a wrong answer in all 5 runs with version 1.6.1 and in none without the skill. With version 1.8 all 5 were right.
- All other answers were correct on every side.
- For the first ten, the runs without the skill and with 1.6.1 are those in `version-1.7.csv`. The difference from version 1.7 is within the usual
  spread. In one of the four runs of "Long build log", Claude printed a list of 1,200 files, which made that task 17% dearer than without the skill.
- **Without a model:** 480 questions about 160 random sheets with merged cells, four ways to write numbers and five ways to write dates were compared with
  plain arithmetic. Version 1.6.1 gave a wrong or incomplete result in 313, version 1.8 in none.

## Length of the session rules

`rules-length.csv` holds 146 runs. A review suggested shortening the rules the hook adds at the start of a session. A version with 93
instead of 145 tokens was tried on eight tasks. It cost more on Haiku, +10% (95% interval +5% to +16%), because the answers got
longer, and made no clear difference on Sonnet, +2% (-7% to +8%, five of the tasks). All answers were correct on both sides, so
the rules stayed as they were. The shorter version was not kept, so this comparison cannot be repeated exactly. To try your own
wording, put it in `setups/name.md` and add `name` to `SETUPS`.

## Run it again

It uses your Claude account: the original 60 runs cost $4.39. `BUDGET` in `bench.py` stops new runs at $13.50.
Run these in a macOS or Linux shell.

```sh
cd benchmarks
npm i rxjs@7.8.2 express
python3 build_tasks.py
python3 bench.py sanity
python3 bench.py 3 "" new-results.jsonl
```

For the document, chat, new, app and deep-folder tasks, build their files and pick a set:

```sh
pip install python-docx openpyxl python-pptx reportlab pypdf
pip download pypdf==7.4.2 --no-deps --no-binary :all:
python3 build_more.py
SET=documents MODEL=haiku python3 bench.py 6 "" documents.jsonl
```

The sets are `documents`, `calculations`, `mixed-chat`, `explain-chat`, `new`, `app`, `deep`, `medium`, `details` and `everyday`. Their questions and graders are in
`more_tasks.py`. Those runs were first made with several separate scripts. They were joined into these files afterwards, and the
task files they build were compared with the originals.

`python3 tables.py` rebuilds the tables in the main README from the CSV files. A test fails if the two do not match.
