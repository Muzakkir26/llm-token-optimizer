"""Rebuilds the result tables in README.md, and the figures in CHANGELOG.md, from the CSV files here.

  python benchmarks/tables.py           write them into README.md
  python benchmarks/tables.py --check   fail if README.md does not match the CSV files
"""
import csv
import os
import random
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
README, CHANGELOG = (os.path.join(os.path.dirname(HERE), n) for n in ("README.md", "CHANGELOG.md"))
SONNET, HAIKU = "Sonnet 5.6", "Haiku 5.5"


def rows(name, **want):
    with open(os.path.join(HERE, name), newline="") as fh:
        return [r for r in csv.DictReader(fh) if all(r[k] == v for k, v in want.items())]


def mean(values):
    return sum(values) / len(values)


def costs(data, task, setup):
    """{setup: {task: [cost of each run]}}"""
    out = defaultdict(lambda: defaultdict(list))
    for r in data:
        out[r[setup]][r[task]].append(float(r["cost_usd"]))
    return out


def total(per_task):
    return sum(mean(v) for v in per_task.values())


def percent(new, old):
    change = round(100 * (new / old - 1))
    return "%+d%%" % change if change else "0%"


def change(data, task, setup, new, old):
    c = costs(data, task, setup)
    assert set(c[new]) == set(c[old])
    return percent(total(c[new]), total(c[old]))


def interval(data, task, setup, new, old, rounds=4000):
    """95% interval of the change, from resampling the runs of each task."""
    c, rnd = costs(data, task, setup), random.Random(1)

    def draw(arm):
        return sum(mean([v[int(rnd.random() * len(v))] for _ in v]) for _, v in sorted(c[arm].items()))
    got = sorted(draw(new) / draw(old) - 1 for _ in range(rounds))
    return "%+.0f%% to %+.0f%%" % (100 * got[int(rounds * 0.025)], 100 * got[int(rounds * 0.975)])


def table(head, body):
    lines = ["| %s |" % " | ".join(r) for r in [head] + body]
    return "\n".join(lines[:1] + ["|" + "---|" * len(head)] + lines[1:])


def bold(cells):
    return ["**%s**" % c for c in cells]


def first():
    names = {"handbook": "Three facts from a long handbook", "rxjs": "Question across many source files",
             "changelog": "Three facts from a long changelog", "csvbug": "Bug fix, CSV module", "buildlog": "Long build log",
             "session": "Four-question session", "statbug": "Failing test suite", "overview": "Write docs from code",
             "serverlog": "Long server log", "argbug": "Bug fix, argument parser"}
    c = costs(rows("results.csv"), "task", "skill")
    old, new = c["without"], c["with"]
    body = [[names[t], "$%.3f" % mean(old[t]), "$%.3f" % mean(new[t]), percent(mean(new[t]), mean(old[t]))]
            for t in sorted(names, key=lambda t: mean(new[t]) / mean(old[t]))]
    body.append(bold(["All tasks", "$%.3f" % total(old), "$%.3f" % total(new), percent(total(new), total(old))]))
    return table(["Task", "Without", "With", "Change"], body)


def documents():
    names = {"PDF contract": "Three clauses in a PDF contract", "Word minutes": "Two decisions in Word meeting minutes",
             "Excel sales": "Two invoices in an Excel file", "PDF release notes": "Two facts in PDF release notes"}
    s = costs(rows("documents.csv", model=SONNET), "question", "setup")
    h = costs(rows("documents.csv", model=HAIKU), "question", "setup")
    old, new = "no skill", "skill and hook"
    body = [[name, "$%.3f" % mean(s[old][q]), "$%.3f" % mean(s[new][q]), percent(mean(s[new][q]), mean(s[old][q])),
             percent(mean(h[new][q]), mean(h[old][q]))] for q, name in names.items()]
    body.append(bold(["All questions", "$%.3f" % total(s[old]), "$%.3f" % total(s[new]),
                      percent(total(s[new]), total(s[old])), percent(total(h[new]), total(h[old]))]))
    return table(["Question", "Sonnet 5.6, without", "With", "Change", "Haiku 5.5, change"], body)


def chats():
    body = []
    for label, start in (("One chat with ten questions about documents and code", "ten-question"),
                         ("Adding up and comparing rows of a spreadsheet", "calculation")):
        body.append([label] + [change([r for r in rows("more.csv", model=m) if r["test"].startswith(start)
                                       and r["setup"] != "skill only"], "test", "setup", "skill and hook", "no skill")
                               for m in (SONNET, HAIKU)])
    return table(["Test", SONNET, HAIKU], body)


def new():
    ours, body = "llm-token-optimizer", []

    def add(label, data, setup):
        cells = [label]
        for m in (SONNET, HAIKU):
            part = [r for r in data if r["model"] == m]
            cells.append("%s (%s)" % (change(part, "task", "setup", setup, "no skill"),
                                      interval(part, "task", "setup", setup, "no skill")))
        body.append(cells)
    add('Seven new tasks: a bug fix, a log, a code question, a real PDF and three "explain this" questions',
        rows("new-tasks.csv", round="new tasks"), ours)
    add('One chat with ten "explain this" questions', rows("new-tasks.csv", round="ten-question chat"), ours)
    for task, label in (("connected app", "A question about data from a connected app (MCP)"),
                        ("JSON from a command", "A question about JSON that a command prints"),
                        ("search with bundled files", "A code search that also hits bundled files")):
        add(label, rows("new-tasks.csv", round="app data", task=task), "version 1.2")
    return table(["Test", SONNET, HAIKU], body)


def latest(version, old="no skill", skip=()):
    """The figures in the sentences about one version."""
    parts = [[r for r in rows("version-%s.csv" % version, model=m) if r["task"] not in skip] for m in (SONNET, HAIKU)]
    return " and ".join("%s (%s) on %s" % (change(p, "task", "setup", "version " + version, old),
                                           interval(p, "task", "setup", "version " + version, old), m)
                        for p, m in zip(parts, (SONNET, HAIKU)))


def main():
    with open(README, encoding="utf-8") as fh:
        text = old = fh.read()
    with open(CHANGELOG, encoding="utf-8") as fh:
        log = old_log = fh.read()
    for name, make in (("first", first), ("documents", documents), ("chats", chats), ("new", new)):
        text, n = re.subn(r"(?s)(<!-- table: %s -->\n).*?(\n<!-- end -->)" % name, lambda m: m[1] + make() + m[2], text)
        assert n == 1, name
    for start, figures, end in ((r"six log, search and app tasks: ", latest("1.3"), r"\. All answers"),
                                (r"project with deep folders: ", latest("1.4"), r" against no skill"),
                                (r"Against version 1\.3\.2 it was ", latest("1.4", "version 1.3.2"), r"\. All"),
                                (r"medium-sized source files: ", latest("1.5", skip=("overview",)), r" against no skill")):
        log, n = re.subn("(%s).*?(%s)" % (start, end), lambda m: m[1] + figures + m[2], log)
        assert n == 1, start
    if "--check" in sys.argv:
        sys.exit("README.md or CHANGELOG.md does not match the CSV files. Run benchmarks/tables.py" if (text, log) != (old, old_log) else 0)
    for path, content in ((README, text), (CHANGELOG, log)):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)


if __name__ == "__main__":
    main()
