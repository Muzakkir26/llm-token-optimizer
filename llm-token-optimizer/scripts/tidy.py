#!/usr/bin/env python3
"""Rewrite JSON with fewer tokens and no data lost.

  tidy.py data.json
  some-command --json | tidy.py -

A list of records becomes a table: the column names once, then one row per record.
An empty place in a row means that the record does not have that field.
Columns with the same value in every record are named once. All other JSON only loses
its line breaks and spaces. JSON that could change in the process is printed unchanged.
"""
import json
import os
import re
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
MIN_ROWS = 5
MARK = "\ue000"  # goes around numbers such as 19.90, which Python would write as 19.9


class Unsafe(ValueError):
    """The text would not survive a round trip."""


def parse(text):
    """The value of a JSON text, or of JSON Lines as a list."""
    if MARK in text or "\\ue000" in text.lower():
        raise Unsafe("private character in the text")

    def number(s):
        return float(s) if repr(float(s)) == s else MARK + s + MARK

    def whole(s):
        return int(s) if str(int(s)) == s else MARK + s + MARK

    def pairs(items):
        if len({k for k, _ in items}) != len(items):
            raise Unsafe("repeated key")
        return dict(items)

    def constant(s):
        raise Unsafe(s)

    options = dict(parse_float=number, parse_int=whole, object_pairs_hook=pairs, parse_constant=constant)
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
    return re.sub('"%s([^"]*)%s"' % (MARK, MARK), r"\1", json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def fits_table(rows):
    """Records whose fields mostly overlap. A few may be missing here and there."""
    if not all(isinstance(r, dict) and r for r in rows):
        return False
    names = {k for r in rows for k in r}
    return sum(map(len, rows)) >= 0.6 * len(names) * len(rows)


def same_keys(rows):
    return (all(isinstance(r, dict) and r for r in rows) and
            all(r.keys() == rows[0].keys() for r in rows) and not any("." in k for k in rows[0]))


def flatten(rows):
    """Turn {"owner": {"id": 1}} into {"owner.id": 1} where every record has the same shape."""
    while True:
        nested = [k for k in rows[0] if all(k in r for r in rows) and same_keys([r[k] for r in rows])]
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
    fixed = [k for k in rows[0] if all(k in r and dump(r[k]) == first[k] for r in rows)]
    out = ["%s: %d records, one per line" % (name, len(rows))]
    if fixed:
        out.append("the same in every record: " + dump({k: rows[0][k] for k in fixed}))
    columns = [k for k in dict.fromkeys(k for r in rows for k in r) if k not in fixed]
    if columns:
        if any(k not in r for r in rows for k in columns):
            out[0] += ", an empty place means the record has no such field"
        out.append(dump(columns))
        out += ["[%s]" % ",".join(dump(r[k]) if k in r else "" for k in columns) for r in rows]
    return out


def tidy(text):
    """The shorter text, or None if this is not JSON or cannot be rewritten safely."""
    try:
        value = parse(text)
    except (ValueError, RecursionError):
        return None
    tables, names = [], set()

    def walk(v, path):
        if isinstance(v, list) and len(v) >= MIN_ROWS and fits_table(v):
            name, n = path or "list", 1
            while name in names:  # {"a.b": ...} and {"a": {"b": ...}} have the same path
                n += 1
                name = "%s (%d)" % (path, n)
            names.add(name)
            tables.append(table(name, v))
            return "see table %s below" % name
        if isinstance(v, dict):
            return {k: walk(x, "%s.%s" % (path, k) if path else k) for k, x in v.items()}
        return v

    rest = walk(value, "")
    head = [] if isinstance(value, list) and tables else [dump(rest)]
    return "\n".join(head + [ln for t in tables for ln in t])


# Commands that print a file as it is. The exact text may be needed for an edit.
PRINTS_FILE = re.compile(r"\b(?:cat|sed|head|tail|less|more|bat|awk|diff|Get-Content|gc|tidy\.py|skim\.py)\b|(?:^|[;&|(]\s*)type\s|\bgit\s+(?:show|diff)\b")


def shorter(text, at_least=3000):
    """tidy(), but only if it clearly pays."""
    if len(text) < at_least or text.lstrip()[:1] not in ("{", "["):
        return None
    new = tidy(text)
    return new if new and len(new) < 0.8 * len(text) else None


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
    from count_tokens import read_text  # here, because hook.py imports this file and has to start fast
    try:
        text = read_text(sys.argv[1])
    except (ValueError, OSError) as exc:
        sys.exit("tidy: %s: %s" % (sys.argv[1], exc))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(tidy(text) or text.rstrip("\n"))


if __name__ == "__main__":
    main()
