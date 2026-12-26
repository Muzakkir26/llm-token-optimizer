# Benchmark

`results.csv` holds all 60 runs. Costs are the ones Claude Code reported.

- **Setup.** Claude Sonnet 5.6, Claude Code 2.1.358, a new folder for each run, random order, no other plugins or
  connectors. The "with" side had the skill in `.claude/skills` and the hook installed.
- **Prompts.** Plain task requests. None mentions tokens or the skill.
- **Grading.** Bug fixes are compared with the original module on many inputs. Answers are checked for the
  required facts. The checks do not judge style or how pleasant a reply is to read.
- **Fairness.** The hook was tuned on a separate bug-fix task, then frozen. The build-log folder was also used once to
  check that the hook worked. Nothing was changed after seeing these results.
- **Limits.** One model, three runs per task, short tasks. It does not measure long sessions, other models or
  the skill without its hook.

## Run it again

It uses your Claude account: the original 60 runs cost $4.39. `BUDGET` in `bench.py` stops new runs at $13.50.

```sh
cd benchmarks
npm i rxjs@7.8.2 express
python build_tasks.py
python bench.py sanity
python bench.py 3 "" new-results.jsonl
```
