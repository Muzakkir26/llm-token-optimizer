#!/usr/bin/env python3
"""Show where the tokens went in a Claude Code session, and what was wasted.

  audit.py                 the latest session for the current folder
  audit.py --last 5        the latest 5 sessions for the current folder
  audit.py session.jsonl   one transcript

Reads transcripts from ~/.claude/projects. Everything stays on your machine.
Request totals come from the transcript. Per-tool numbers are estimates.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
from count_tokens import count_tokens, method_note  # noqa: E402
from hook_logs import shrink_output  # noqa: E402

BIG_READ = 200


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def label(name, args):
    detail = args.get("file_path") or args.get("command") or args.get("pattern") or args.get("url") \
        or args.get("skill") or args.get("description") or ""
    detail = " ".join(str(detail).split())
    return "%s %s" % (name, detail if len(detail) <= 80 else detail[:77] + "...") if detail else name


class Session:
    def __init__(self, path):
        self.path, self.usage, self.cost, self.bad = path, {}, None, 0
        self.order, calls, self.results, cuts = [], {}, [], []
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    self.bad += 1
                    continue
                if not isinstance(row, dict):
                    continue
                if row.get("type") == "cost-state":
                    self.cost = row.get("totalCostUSD", self.cost)
                if row.get("subtype") == "compact_boundary":
                    cuts.append(len(self.order))
                if row.get("type") == "attachment" and isinstance(row.get("rendered"), list):
                    self.add("(setup and reminders)", {"description": (row.get("attachment") or {}).get("type")},
                             "\n".join(str(r.get("content", "")) for r in row["rendered"] if isinstance(r, dict)))
                message = row.get("message")
                if not isinstance(message, dict):
                    continue
                content = message.get("content")
                blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
                if row.get("type") == "assistant":
                    # One request is written as several rows that repeat its usage.
                    key = message.get("id") or row.get("requestId") or row.get("uuid")
                    if message.get("usage") and message.get("model") != "<synthetic>":
                        if key not in self.usage:
                            self.order.append(key)
                        self.usage[key] = message["usage"]
                    for b in blocks:
                        if b.get("type") == "tool_use":
                            calls[b.get("id")] = (b.get("name", "?"), b.get("input") or {})
                elif row.get("type") == "user":
                    for b in blocks:
                        if b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                            self.add(*calls[b["tool_use_id"]], text_of(b.get("content")))
                    # A skill's instructions arrive as a separate message tied to the call.
                    if row.get("isMeta") and row.get("sourceToolUseID") in calls:
                        self.add(*calls[row["sourceToolUseID"]], text_of(content), extra=True)
        for r in self.results:
            # A result is sent again with every later request, until a compaction.
            end = next((c for c in cuts if c >= r["at"]), len(self.order))
            r["sent"] = r["tokens"] * max(1, end - r["at"])

    def add(self, name, args, text, extra=False):
        self.results.append({"name": name, "args": args, "text": text, "extra": extra,
                             "tokens": count_tokens(text, name != "Skill"), "at": len(self.order)})

    def total(self, field):
        return sum(u.get(field) or 0 for u in self.usage.values())

    def repeats(self):
        """Results identical to an earlier one for the same call. Returns {label: [count, tokens]}."""
        seen, out = set(), collections.OrderedDict()
        for r in self.results:
            if r["name"] not in ("Read", "Bash", "PowerShell", "Grep", "Glob", "WebFetch") or r["tokens"] < 50:
                continue
            args = {k: v for k, v in r["args"].items() if k not in ("description", "timeout")}
            key = (r["name"], json.dumps(args, sort_keys=True), r["text"])
            if key in seen:
                item = out.setdefault(label(r["name"], r["args"]), [0, 0])
                item[0] += 1
                item[1] += r["tokens"]
            seen.add(key)
        return out

    def whole_reads(self):
        return [r for r in self.results if r["name"] == "Read" and r["text"].count("\n") >= BIG_READ
                and not r["args"].get("offset") and not r["args"].get("limit")]

    def noisy(self):
        out = []
        for r in self.results:
            if r["name"] in ("Bash", "PowerShell"):
                shrunk = shrink_output(str(r["args"].get("command", "")), r["text"])
                short = shrunk and shrunk[0]
                if short is not None:
                    out.append((r, r["tokens"] - count_tokens(short, True)))
        return out


def report(s, top):
    print("session: %s" % s.path)
    if not s.order:
        print("no model requests in this transcript\n")
        return
    fields = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    fresh, written, cached = (s.total(f) for f in fields)
    context = [sum(s.usage[k].get(f) or 0 for f in fields) for k in s.order]
    print("requests: %d | largest context: %s tokens%s" % (
        len(s.order), format(max(context), ","), " | last recorded cost: $%.2f" % s.cost if s.cost else ""))
    print("input: %s new, %s written to cache, %s read from cache | output: %s" % tuple(
        format(n, ",") for n in (fresh, written, cached, s.total("output_tokens"))))
    if s.bad:
        print("unreadable lines skipped: %d" % s.bad)

    print("\nBy source (estimated tokens)\n%8s %10s %12s  %s" % ("calls", "tokens", "with resends", "source"))
    tools = collections.defaultdict(lambda: [0, 0, 0])
    for r in s.results:
        for n, v in enumerate((not r["extra"], r["tokens"], r["sent"])):
            tools[r["name"]][n] += v
    for name, (calls, tokens, sent) in sorted(tools.items(), key=lambda kv: -kv[1][2])[:top]:
        print("%8d %10s %12s  %s" % (calls, format(tokens, ","), format(sent, ","), name))

    print("\nLargest results")
    for r in sorted(s.results, key=lambda r: -r["tokens"])[:top]:
        if r["tokens"] >= 500:
            print("%8s  %s" % (format(r["tokens"], ","), label(r["name"], r["args"])))

    print("\nAvoidable")
    repeats, reads, noisy = s.repeats(), s.whole_reads(), s.noisy()
    for name, (count, tokens) in sorted(repeats.items(), key=lambda kv: -kv[1][1])[:top]:
        print("%8s  repeated %dx with the same result: %s" % (format(tokens, ","), count, name))
    for r in sorted(reads, key=lambda r: -r["tokens"])[:top]:
        print("%8s  whole file read, %d lines: %s" % (
            format(r["tokens"], ","), r["text"].count("\n") + 1, label("Read", r["args"])))
    for r, saved in sorted(noisy, key=lambda x: -x[1])[:top]:
        print("%8s  could be cut from this log: %s" % (format(saved, ","), label(r["name"], r["args"])))
    if not (repeats or reads or noisy):
        print("  nothing stood out")
    if reads or noisy:
        print("\nhook.py --install catches whole-file reads and long logs automatically.")
    agents = glob.glob(os.path.join(re.sub(r"\.jsonl$", "", s.path), "subagents", "**", "*.jsonl"), recursive=True)
    if agents:
        subs = [Session(p) for p in agents]
        print("\nsub-agents: %d, with %s output tokens and %s input tokens including cache, not counted above" % (
            len(subs), format(sum(x.total("output_tokens") for x in subs), ","),
            format(sum(x.total(f) for x in subs for f in fields), ",")))
    print()


def find_sessions(folder, last):
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    name = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(folder))
    files = glob.glob(os.path.join(glob.escape(os.path.join(base, "projects", name)), "*.jsonl"))
    return sorted(files, key=os.path.getmtime, reverse=True)[:last]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", nargs="?", help="a .jsonl transcript (default: latest for this folder)")
    ap.add_argument("--project", default=".", metavar="DIR", help="look up sessions for this folder")
    ap.add_argument("--last", type=int, default=1, metavar="N", help="how many recent sessions (default: 1)")
    ap.add_argument("--top", type=int, default=8, metavar="N", help="rows per section (default: 8)")
    args = ap.parse_args()
    if args.last < 1 or args.top < 1:
        ap.error("--last and --top must be at least 1")
    paths = [args.transcript] if args.transcript else find_sessions(args.project, args.last)
    if not paths:
        sys.exit("audit: no Claude Code sessions found for %s" % os.path.abspath(args.project))
    for path in paths:
        try:
            report(Session(path), args.top)
        except OSError as exc:
            sys.exit("audit: %s" % exc)
    print("method: %s" % method_note())


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
