# Benchmark

`results.csv` holds all 60 runs. Costs are the ones Claude Code reported.

- **Setup.** Claude Sonnet 5.6, Claude Code 2.1.358, a new folder for each run, random order, no other plugins or
  connectors. The "with" side had the skill in `.claude/skills` and the hook installed.
- **Prompts.** Plain task requests. None mentions tokens or the skill.
- **Grading.** Bug fixes are compared with the original module on many inputs. Answers are checked for the
  required facts. The checks do not judge style or how pleasant a reply is to read.
- **Fairness.** The hook was tuned on a separate bug-fix task, then frozen. The build-log folder was also used once to
  check that the hook worked. Nothing was changed after seeing these results.
- **Version.** Both sets of runs used the skill as it was at commit 56c7844, before it could read documents and before
  the hook checked permission rules. Document files were not
  part of it.
- **Second model.** On Haiku 5.5 the same ten tasks, four runs per side, cost 6% less with the skill (95% interval -13% to +1%).
- **Limits.** Few runs per task, short tasks.

## Comparison with other skills

`comparison.csv` holds a second set of 120 runs, made later with the same skill version and the same tasks.
another skill (commit e8c4904) was pasted into `CLAUDE.md`, as its README says. The earlier rules-only
skill was also put in `CLAUDE.md` so that it always applied.

Ranges are 95% intervals for total cost against no skill: this skill -18% to -11%, another skill -3% to +6%,
earlier skill -7% to +19%. The last is wide because one of its runs read the whole handbook. Without that
run it is -4%. The author of this skill ran the comparison and chose the tasks, so check it yourself.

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

## Run it again

It uses your Claude account: the original 60 runs cost $4.39. `BUDGET` in `bench.py` stops new runs at $13.50.

```sh
cd benchmarks
npm i rxjs@7.8.2 express
python build_tasks.py
python bench.py sanity
python bench.py 3 "" new-results.jsonl
```
