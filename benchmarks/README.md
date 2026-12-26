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
- **Second model.** On Haiku 5.5 the same ten tasks, four runs per side, cost 6% less with the skill (95% interval -12% to 0%).
- **Limits.** Few runs per task, short tasks. It does not measure long sessions.

## Comparison with other skills

`comparison.csv` holds a second set of 120 runs, made later with the same skill version and the same tasks.
another skill (commit e8c4904) was pasted into `CLAUDE.md`, as its README says. The earlier rules-only
skill was also put in `CLAUDE.md` so that it always applied.

Ranges are 95% intervals for total cost against no skill: this skill -15% to -9%, another skill -3% to +4%,
earlier skill -6% to +14%. The last is wide because one of its runs read the whole handbook. Without that
run it is -4%. The author of this skill ran the comparison and chose the tasks, so check it yourself.

## Documents

`documents.csv` holds 84 runs on four made-up or converted files of about 680 to 2,300 lines, with search terms and answers
fixed before the runs. An earlier round of questions gave -6% on Sonnet and -38% on Haiku. It led to two fixes, shorter
outlines and section titles in PDF results, so new files and questions were written for the final round shown here.
95% intervals: Sonnet with the hook -41% to -37%, Haiku with the hook -54% to -44%, Haiku with the skill only
-27% to +2%. The files are clean text, so expect less from scans and complex layouts.

## Run it again

It uses your Claude account: the original 60 runs cost $4.39. `BUDGET` in `bench.py` stops new runs at $13.50.

```sh
cd benchmarks
npm i rxjs@7.8.2 express
python build_tasks.py
python bench.py sanity
python bench.py 3 "" new-results.jsonl
```
