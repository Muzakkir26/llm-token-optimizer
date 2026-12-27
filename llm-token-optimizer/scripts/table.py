#!/usr/bin/env python3
"""Filter, count and add up rows of a spreadsheet without printing it.

  table.py sales.xlsx                                    sheets and columns
  table.py sales.xlsx --where "Region=East" --where "Status=Overdue" --sum Total
  table.py sales.csv --sum Total --by Region             one total per region
  table.py sales.csv --where "Date=2025-06" --sum Total --by Date:month
  table.py sales.csv --where "Total>1000" --cols "Invoice,Customer,Total"

Works on .xlsx, .xlsm, .csv and .tsv. Conditions are = != > < >= <= and ~ (contains),
in any letter case. Several --where must all be true. Dates are written YYYY-MM-DD,
and Date=2025-06 or Date=2025 means the whole month or year. "INV*" matches a start.
Rows labelled Total or Subtotal are left out, and cells that are not numbers are
reported, so a sum is never quietly wrong. Amounts in different currencies are not added up.
"""
import argparse
import csv
import io
import os
import re
import sys
from decimal import Decimal, InvalidOperation

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
from documents import HIDDEN, SHEETS, DocumentError, extract  # noqa: E402
from count_tokens import read_text  # noqa: E402


def number(cell):
    """The value of a plain number, 1,240.50, $5 or (5). None for anything unclear."""
    text = cell.strip()
    negative = text.startswith("(") and text.endswith(")")
    text = re.sub(r"^([-+]?)\s*[$€£¥]\s*|\s*[€£$¥]$", r"\1", text.strip("()") if negative else text)
    if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    elif not re.fullmatch(r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?", text):
        return None
    try:
        return -Decimal(text) if negative else Decimal(text)
    except InvalidOperation:
        return None


def currency(cell):
    m = re.search("[$\u20ac\u00a3\u00a5]", cell)
    return m.group() if m else ""


def show_number(value, average=False):
    """At least two decimals, and more where two would hide something, such as 0.004."""
    places = 2 if average and abs(value) >= 1 else 6 if abs(value) >= Decimal("0.001") else 12
    try:
        value = value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        return str(value)  # too many digits to round
    if value == value.to_integral_value():
        return format(value.to_integral_value(), "f")
    whole, _, part = format(value, "f").partition(".")
    return "%s.%s" % (whole, part.rstrip("0").ljust(2, "0"))


COMMENTS = {}  # (sheet name, row number): its comments


def sheets(path):
    """Return [(sheet name, [(row number, cells)])]."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in SHEETS:
        text = read_text(path)
        try:
            dialect = csv.Sniffer().sniff(text[:20000], ",;\t|") if ext != ".tsv" else csv.excel_tab
        except csv.Error:
            dialect = csv.excel
        rows = csv.reader(io.StringIO(text), delimiter=dialect.delimiter)
        return [("", [(n, row) for n, row in enumerate(rows, 1) if any(c.strip() for c in row)])]
    out = []
    for line in extract(path).split("\n"):
        m = re.match(r"(\d+): (.*)$", line)
        if line.startswith("# Sheet: "):
            out.append((re.sub(r" \(hidden\)$", "", line[9:]), []))
        elif m and out:
            out[-1][1].append((int(m.group(1)), next(csv.reader([m.group(2)]))))
        elif out and re.match(r"- Comment on [A-Z]+\d+: ", line):
            COMMENTS.setdefault((out[-1][0], int(re.search(r"\d+", line).group())), []).append(line)
    return out


def header_of(rows, wanted):
    """Index of the first row holding every wanted column, or of the first row with two or more cells."""
    for i, (_, row) in enumerate(rows[:30]):
        names = [c.strip().lower() for c in row]
        if all(w.lower() in names for w in wanted) if wanted else sum(map(bool, names)) > 1:
            return i
    return None


def condition(text):
    m = re.match(r"\s*(.+?)\s*(!=|>=|<=|=|>|<|~)\s*(.*?)\s*$", text)
    if not m:
        sys.exit("table: cannot read the condition %r. Write it like \"Region=East\"." % text)
    return m.groups()


def holds(cell, op, value):
    cell, a, b = cell.strip(), number(cell), number(value)
    if op == "~":
        return value.lower() in cell.lower()
    if op in ("=", "!=") and value.endswith("*"):
        return cell.lower().startswith(value[:-1].lower()) == (op == "=")
    if re.match(r"\d{4}-\d\d-\d\d", cell) and re.fullmatch(r"\d{4}(-\d\d)?", value):
        cell, value, a, b = cell[:len(value)], value, None, None  # a whole month or year
    if a is None or b is None:
        a, b = cell.lower(), value.lower()
        # Text has no useful order, except ISO dates.
        if op not in ("=", "!=") and not (re.match(r"\d{4}(-\d\d|$)", a) and re.match(r"\d{4}(-\d\d|$)", b)):
            return False
        if op in ("<=", ">", "=", "!=") and len(b) == 10 and re.match(r"\d{4}-\d\d-\d\d ", a):
            a = a[:10]  # a whole day, whatever the time
    return {"=": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--where", action="append", default=[], metavar="COND", help='for example "Status=Paid"')
    ap.add_argument("--sum", metavar="COLUMN", help="total, average, lowest and highest of this column")
    ap.add_argument("--by", metavar="COLUMN", help="one line per value of this column. For dates, Date:month or Date:year")
    ap.add_argument("--cols", metavar="A,B", help="columns to list")
    ap.add_argument("--sheet", metavar="NAME", help="sheet to use (default: the first with these columns)")
    ap.add_argument("--max", type=int, metavar="N", help="most rows or groups to print (default: 20 rows, 60 groups)")
    args = ap.parse_args()
    period = 0
    if args.by and re.search(r":(month|year)$", args.by, re.I):
        period = 7 if args.by.lower().endswith("month") else 4
        args.by = args.by.rsplit(":", 1)[0]
    try:
        book = sheets(args.file)
    except (DocumentError, ValueError, OSError, csv.Error) as exc:
        sys.exit("table: %s: %s" % (args.file, exc))
    conditions = [condition(w) for w in args.where]
    cols = [c.strip() for c in (args.cols or "").split(",") if c.strip()]
    wanted = [c for c, _, _ in conditions] + cols + [c for c in (args.sum, args.by) if c]
    if args.sheet:
        book = [b for b in book if b[0].lower() == args.sheet.lower()]
    if not wanted:
        for name, rows in book:
            at = header_of(rows, [])
            print("%s%d rows | columns: %s" % (name + " | " if name else "", len(rows) - (at or 0) - 1 if rows else 0,
                                               ", ".join(c for c in rows[at][1] if c) if at is not None else "none found"))
        return
    for name, rows in book:
        at = header_of(rows, wanted)
        if at is not None:
            break
    else:
        known = ["%s: %s" % (n or "columns", ", ".join(c for c in r[header_of(r, [])][1] if c))
                 for n, r in book if header_of(r, []) is not None]
        sys.exit("table: no sheet has all of: %s\n%s" % (", ".join(wanted), "\n".join(known)))
    names = [c.strip().lower() for c in rows[at][1]]
    twice = sorted({w for w in wanted if names.count(w.lower()) > 1})
    if twice:
        sys.exit("table: more than one column is called %s" % ", ".join(twice))
    place = {w: names.index(w.lower()) for w in wanted}
    get = lambda row, col: row[place[col]].strip() if place[col] < len(row) else ""  # noqa: E731
    body, totals = [], 0
    for n, row in rows[at + 1:]:
        first = next((c for c in row if c.strip()), "")
        if re.match(r"(grand |sub-?)?totals?\b[\s:]*$", first.strip(), re.I):
            totals += 1
        elif all(holds(get(row, c), op, v) for c, op, v in conditions):
            body.append((n, row))
    groups = {}
    for n, row in body:
        key = get(row, args.by) if args.by else ""
        groups.setdefault(key[:period] if period else key, []).append((n, row))
    most = args.max or (60 if args.by else 20)
    # Said first, so that it is not lost when the output is cut or filtered.
    cut = " | ONLY %d OF %d GROUPS SHOWN" % (most, len(groups)) if args.by and len(groups) > most else ""
    print("%s%d of %d rows match%s" % (name + ": " if name else "", len(body), len(rows) - at - 1 - totals, cut))
    if not body:
        for col in dict.fromkeys(c for c, _, _ in conditions):
            print("%s holds, for example: %s" % (col, ", ".join(list(dict.fromkeys(
                get(r, col) for _, r in rows[at + 1:] if get(r, col)))[:6])))
        return
    unseen = sum(n in HIDDEN.get(name, ()) for n, _ in body)
    if unseen:
        print("CAREFUL: %d of these rows are hidden in Excel, and are included here" % unseen)
    if totals:
        print("left out: %d total or subtotal rows" % totals)
    if args.sum:
        signs = sorted({currency(get(r, args.sum)) for _, r in body if number(get(r, args.sum)) is not None} - {""})
        if len(signs) > 1:
            print("NOT ADDED UP: %s mixes currencies (%s). Take one at a time, for example --where \"%s~%s\"" % (
                args.sum, ", ".join(signs), args.sum, signs[0]))
            return
        for at_col, title in enumerate(names):
            held = sorted({r[at_col].strip() for _, r in body if at_col < len(r)} - {""})
            if title in ("currency", "currency code", "ccy", "curr") and len(held) > 1 and (args.by or "").lower() != title:
                print("CAREFUL: these rows have several currencies (%s). Use --by %s or a --where for one of them" % (
                    ", ".join(held[:6]), rows[at][1][at_col].strip()))
        lines, odd, everything = [], [], []
        for key, members in groups.items():
            values = []
            for n, row in members:
                value = number(get(row, args.sum))
                if value is not None:
                    values.append(value)
                elif get(row, args.sum):
                    odd.append("row %d: %s" % (n, get(row, args.sum)[:30]))
            everything += values
            if values:
                lines.append((sum(values), "%s%s = %s | rows %d | average %s | lowest %s | highest %s" % (
                    key + ": " if args.by else "", args.sum, show_number(sum(values)), len(values),
                    show_number(sum(values) / len(values), True), show_number(min(values)), show_number(max(values)))))
        if args.by and everything:
            print("ALL GROUPS: %s = %s | rows %d" % (args.sum, show_number(sum(everything)), len(everything)))
        if not period:
            lines.sort(key=lambda x: -x[0])
        for _, line in lines[:most]:
            print(line)
        if len(lines) > most:
            print("... %d more groups (raise --max)" % (len(lines) - most))
        if odd:
            print("NOT INCLUDED, not a plain number: %d cells, such as %s" % (len(odd), "; ".join(odd[:3])))
    elif args.by:
        ranked = sorted(groups.items(), key=lambda kv: -len(kv[1]))
        for key, members in ranked[:most]:
            print("%s: %d rows" % (key or "(empty)", len(members)))
        if len(ranked) > most:
            print("... %d more groups (raise --max)" % (len(ranked) - most))
    if cols or not (args.sum or args.by):
        pick = cols or None
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(["row"] + (pick or [c for c in rows[at][1]]))
        for n, row in body[:most]:
            out.writerow([n] + ([get(row, c) for c in pick] if pick else row))
        if len(body) > most:
            print("... %d more rows (raise --max)" % (len(body) - most))
    said = [c for n, _ in body for c in COMMENTS.get((name, n), ())]
    for line in said[:10]:
        print(line[:400])
    if len(said) > 10:
        print("... %d more comments on these rows. Search with skim.py --find \"Comment on\"" % (len(said) - 10))


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
