#!/usr/bin/env python3
"""Rewrite JSON with fewer tokens and no data lost.

  tidy.py data.json
  some-command --json | tidy.py -

A list of records becomes a table: the column names once, then one row per record.
Columns with the same value in every record are named once. All other JSON only loses
its line breaks and spaces. JSON that could change in the process is printed unchanged.
"""
import json
import re
import sys

sys.dont_write_bytecode = True
MIN_ROWS = 5


class Unsafe(ValueError):
    """The text would not survive a round trip."""


def parse(text):
    """The value of a JSON text, or of JSON Lines as a list."""
    def number(s):
        if repr(float(s)) != s:
            raise Unsafe(s)
        return float(s)

    def pairs(items):
        if len({k for k, _ in items}) != len(items):
            raise Unsafe("repeated key")
        return dict(items)

    def constant(s):
        raise Unsafe(s)

    options = dict(parse_float=number, object_pairs_hook=pairs, parse_constant=constant)
    try:
        return json.loads(text, **options)
    except Unsafe:
        raise
    except ValueError:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) < MIN_ROWS:
            raise
        rows = [json.loads(ln, **options) for ln in lines]
        if not all(isinstance(r, dict) for r in rows):
            raise ValueError("not JSON Lines")
        return rows


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def same_keys(rows):
    return (all(isinstance(r, dict) and r for r in rows) and
            all(r.keys() == rows[0].keys() for r in rows) and not any("." in k for k in rows[0]))


def flatten(rows):
    """Turn {"owner": {"id": 1}} into {"owner.id": 1} where every record has the same shape."""
    while True:
        nested = [k for k in rows[0] if same_keys([r[k] for r in rows])]
        if not nested:
            return rows
        flat = []
        for r in rows:
            new = {}
            for k, v in r.items():
                if k in nested:
                    new.update(("%s.%s" % (k, inner), x) for inner, x in v.items())
                else:
                    new[k] = v
            flat.append(new)
        rows = flat


def table(name, rows):
    if not any("." in k for r in rows for k in r):
        rows = flatten(rows)
    first = {k: dump(v) for k, v in rows[0].items()}
    fixed = [k for k in rows[0] if all(dump(r[k]) == first[k] for r in rows)]
    out = ["%s: %d records, one per line" % (name, len(rows))]
    if fixed:
        out.append("the same in every record: " + dump({k: rows[0][k] for k in fixed}))
    columns = [k for k in rows[0] if k not in fixed]
    if columns:
        out.append(dump(columns))
        out += [dump([r[k] for k in columns]) for r in rows]
    return out


def tidy(text):
    """The shorter text, or None if this is not JSON or cannot be rewritten safely."""
    try:
        value = parse(text)
    except (ValueError, RecursionError):
        return None
    tables = []

    def walk(v, path):
        if isinstance(v, list) and len(v) >= MIN_ROWS and same_keys(v):
            tables.append(table(path or "list", v))
            return "see table %s below" % (path or "list")
        if isinstance(v, dict):
            return {k: walk(x, "%s.%s" % (path, k) if path else k) for k, x in v.items()}
        return v

    rest = walk(value, "")
    head = [] if isinstance(value, list) and tables else [dump(rest)]
    return "\n".join(head + [ln for t in tables for ln in t])


# Commands that print a file as it is. The exact text may be needed for an edit.
PRINTS_FILE = re.compile(r"\b(?:cat|sed|head|tail|less|more|bat|awk|diff|tidy\.py|skim\.py)\b|\bgit\s+(?:show|diff)\b")


def shorter(text, at_least=3000):
    """tidy(), but only if it clearly pays."""
    if len(text) < at_least or text.lstrip()[:1] not in ("{", "["):
        return None
    new = tidy(text)
    return new if new and len(new) < 0.8 * len(text) else None


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    if sys.argv[1] == "-":
        text = sys.stdin.buffer.read().decode("utf-8", "replace")
    else:
        with open(sys.argv[1], encoding="utf-8-sig") as fh:
            text = fh.read()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(tidy(text) or text.rstrip("\n"))


if __name__ == "__main__":
    main()
