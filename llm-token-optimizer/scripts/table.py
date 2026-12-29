#!/usr/bin/env python3
"""Filter, count and add up rows of a spreadsheet without printing it.

  table.py sales.xlsx                                    sheets and columns
  table.py sales.xlsx --where "Region=East" --where "Status=Overdue" --sum Total
  table.py sales.csv --sum Total --by Region             one total per region
  table.py sales.csv --where "Date=2025-06" --sum Total --by Date:month
  table.py sales.csv --where "Total>1000" --cols "Invoice,Customer,Total"

Works on .xlsx, .xlsm, .ods, .csv and .tsv. Conditions are = != > < >= <= and ~ (contains),
in any letter case. Several --where must all be true. Dates are written YYYY-MM-DD,
and Date=2025-06 or Date=2025 means the whole month or year. "INV*" matches a start.
Rows labelled Total or Subtotal are left out, and cells that are not numbers are
reported, so a sum is never quietly wrong. Amounts in different currencies are not added up.
"""
import argparse
import csv
import datetime
import io
import os
import re
import sys
from decimal import Decimal, InvalidOperation

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
from documents import HIDDEN, MERGED, SHEETS, DocumentError, extract  # noqa: E402
from count_tokens import read_text  # noqa: E402


MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SIGNS = "$\u20ac\u00a3\u00a5\u20b9"
CODES = "EUR|USD|GBP|CHF|JPY|CNY|INR|SEK|NOK|DKK|PLN|CAD|AUD"


def day(cell, first=None):
    """The ISO form of a date such as 13/06/2025, 13.06.2025, 7 June 2025 or 2025/06/13, or None.
    first says whether the day or the month comes first in 03/06/2025: "day", "month" or None for not known."""
    text = cell.strip()
    m = re.match(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d\d)(?!\d)[ T,]*(.*)$", text)
    if m:
        a, b, year = int(m.group(1)), int(m.group(3)), int(m.group(4))
        year += 0 if year > 99 else 2000 if year < 70 else 1900
        first = "day" if m.group(2) == "." else first
        if not first:
            return None
        d, mon, rest = (a, b, m.group(5)) if first == "day" else (b, a, m.group(5))
    else:
        m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})(?!\d)[ T]*(.*)$", text)
        if m:
            year, mon, d, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        else:
            m = re.match(r"(?:(\d{1,2})(?:st|nd|rd|th)?[ -])?([A-Za-z]{3,9})\.?[ -](?:(\d{1,2})(?:st|nd|rd|th)?,? )?(\d{4})(?!\d)[ ,]*(.*)$", text)
            if not m or m.group(2)[:3].lower() not in MONTHS or not (m.group(1) or m.group(3)):
                return None
            d, mon, year, rest = int(m.group(1) or m.group(3)), MONTHS.index(m.group(2)[:3].lower()) + 1, int(m.group(4)), m.group(5)
    try:
        return str(datetime.date(year, mon, d)) + (" " + rest if rest else "")
    except ValueError:
        return None


def order_of(cells):
    """Whether 03/06/2025 in these cells has the day or the month first. None if they do not settle it."""
    pairs = [m.groups() for m in (re.match(r"(\d{1,2})[/-](\d{1,2})[/-](?:\d{4}|\d\d)(?!\d)", c.strip()) for c in cells) if m]
    day_first, month_first = any(int(a) > 12 for a, _ in pairs), any(int(b) > 12 for _, b in pairs)
    return None if day_first == month_first else "day" if day_first else "month"


def decimal_comma(cells):
    """True if the cells hold numbers such as 1.240,50 and none such as 1,240.50."""
    cells = [re.sub(r"^[-+(]*(?:[%s]|Rs\.?)?\s*|\s*(?:[%s]|%s)?\)?$" % (SIGNS, SIGNS, CODES), "", c.strip()) for c in cells]
    comma = any(re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+|0,\d+|\d+,(\d{1,2}|\d{4,})|\d{1,3}(\.\d{3}){2,}", c) for c in cells)
    return comma and not any(re.fullmatch(r"\d{1,3}(,\d{3})+\.\d+|0?\.\d+|\d{1,2}(,\d\d)+,\d{3}(\.\d+)?|\d*\.(\d{1,2}|\d{4,})|\d{1,3}(,\d{3}){2,}", c) for c in cells)


def reader(cells, first=None):
    """A function that puts the cells of one column in a form that can be compared: ISO dates and a decimal point."""
    comma, first = decimal_comma(cells), order_of(cells) or first

    def read(cell):
        when = day(cell, first)
        if when:
            return when
        if comma and re.fullmatch(r"[^\d]*[\d.]*(,\d+)?[^\d]*", cell.strip()):
            return cell.replace(".", "").replace(",", ".")
        return cell
    read.comma = comma
    read.unclear = [c for c in cells if not day(c, first) and day(c, "day") or not day(c, first) and day(c, "month")]
    return read


def number(cell):
    """The value of a plain number, 1,240.50, 1 240.50, 1,00,000 (Indian grouping), $5, 5 EUR or (5). None for anything unclear."""
    text = re.sub(r"^(?:%s|Rs\.?)\s*(?=[-\d.])|(?<=\d)\s*(?:%s)$" % (CODES, CODES), "", cell.strip())
    text = re.sub(r"(?<=\d)[ \u00a0\u202f'\u2019](?=\d{3}(?:\D|$))", "", text) if re.search(r"^\D*\d{1,3}(?:[ \u00a0\u202f'\u2019]\d{3})+(?:\.\d+)?\D*$", text) else text
    negative = text.startswith("(") and text.endswith(")")
    text = re.sub(r"^([-+]?)\s*[%s]\s*|\s*[%s]$" % (SIGNS, SIGNS), r"\1", text.strip("()") if negative else text)
    if re.fullmatch(r"[-+]?(?:[1-9]\d{0,2}(,\d{3})+|[1-9]\d?(,\d\d)+,\d{3})(\.\d+)?", text):
        text = text.replace(",", "")
    elif not re.fullmatch(r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?", text):
        return None
    try:
        return -Decimal(text) if negative else Decimal(text)
    except InvalidOperation:
        return None


def currency(cell):
    m = re.search(r"[%s]|\bRs\b|\b(?:%s)\b" % (SIGNS, CODES), cell)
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


DELIMITER = {}  # path: what separates the columns of a CSV file
FILLED = {}  # sheet name: {(row number, column)} that got the value of a merged cell above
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
        DELIMITER[path] = dialect.delimiter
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
    for name, rows in out:  # a merged cell holds for every row it covers
        by_row = dict(rows)
        for col, start, end in MERGED.get(name, ()):
            value = by_row[start][col] if start in by_row and col < len(by_row[start]) else ""
            for n in range(start + 1, min(end, start + 100000) + 1) if value else ():
                if n in by_row:
                    row = by_row[n]
                    row += [""] * (col + 1 - len(row))
                    if not row[col]:
                        row[col] = value
                        FILLED.setdefault(name, set()).add((n, col))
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
    if op in ("=", "!=") and any(re.fullmatch(r"0\d+|\d+[eE]\d+", t) for t in (cell, value)):
        a = None  # a code such as 007 is not 7, and 1E5 is not 100000
    if a is None or b is None:
        a, b = cell.lower(), value.lower()
        # Text has no useful order, except ISO dates.
        if op not in ("=", "!=") and not (re.match(r"\d{4}(-\d\d|$)", a) and re.match(r"\d{4}(-\d\d|$)", b)):
            return None  # cannot be compared
        if op in ("<=", ">", "=", "!=") and len(b) == 10 and re.match(r"\d{4}-\d\d-\d\d ", a):
            a = a[:10]  # a whole day, whatever the time
    return {"=": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


TOTAL = re.compile(r"(?:grand |sub-?)?totals?\b[\s:]*$", re.I)
NAMED_TOTAL = re.compile(r"(?:grand |sub-?)?totals?\b[\s:-]*(?:(?:of|for)\s+)?(\S.*)$|(\S.*?)[\s:-]+(?:grand |sub-?)?totals?[\s:]*$", re.I)


def total_rows(rows, only=None):
    """({row number: label} of the rows that add up others, the same for rows that may do so).

    "Total" alone is one. "East Total" is one if the column also holds East. Any other, such as "Total 2025", is one if its
    number is the sum of the rows above it, so that a customer called Total Energies stays. only: the column to check."""
    sure, maybe, values = {}, {}, {}
    numbers, block, every = {}, {}, {}  # by column: its numbers by row, then [sum, how many] since the last total and of all rows
    marks = []
    for n, row in rows:
        cells = [(col, c.strip()) for col, c in enumerate(row) if c.strip()]
        label_at, label = cells[0] if cells else (0, "")
        named = None if TOTAL.match(label) else NAMED_TOTAL.match(label)
        marks.append((label_at, label, named, next((c for c in cells[1:] if TOTAL.match(c[1])), None)))
    if any(named or later for _, _, named, later in marks):
        for col in range(max(len(r) for _, r in rows)) if only is None else [only]:
            read = reader([r[col].strip() for _, r in rows if col < len(r) and r[col].strip()])
            numbers[col] = {n: number(read(r[col].strip())) for n, r in rows if col < len(r)}
            block[col], every[col] = [0, 0], [0, 0]
    for (n, row), (label_at, label, named, later) in zip(rows, marks):
        if TOTAL.match(label):
            sure[n] = label
        elif named or later:
            if named and label_at not in values:
                values[label_at] = {r[label_at].strip().lower() for _, r in rows if label_at < len(r)}
            known = named and (named.group(1) or named.group(2)).lower() in values[label_at]
            here = [(col, numbers[col][n]) for col in numbers if col != label_at and numbers[col].get(n) is not None]
            right = sum(any(count > 1 and total == value for total, count in (block[col], every[col])) for col, value in here)
            if known or right and 2 * right >= len(here):
                sure[n] = label if named else "%s %s" % (label, later[1])
            else:
                maybe[n] = label
        for col in numbers:
            if n in sure:
                block[col] = [0, 0]
            elif numbers[col].get(n) is not None:
                for group in (block[col], every[col]):
                    group[0] += numbers[col][n]
                    group[1] += 1
    return sure, maybe


def add_up(args, name, rows, at, body, groups, read, place, period, most):
    """Print the sums of one column. False if they would mix currencies."""
    get = lambda row: row[place].strip() if place < len(row) else ""  # noqa: E731
    cells = [get(r) for _, r in rows[at + 1:] if get(r)]
    signs = sorted({currency(get(r)) for _, r in body if number(read(get(r))) is not None} - {""})
    if len(signs) > 1:
        print("NOT ADDED UP: %s mixes currencies (%s). Take one at a time, for example --where \"%s~%s\"" % (
            args.sum, ", ".join(signs), args.sum, signs[0]))
        return False
    for at_col, title in enumerate(c.strip().lower() for c in rows[at][1]):
        held = sorted({r[at_col].strip() for _, r in body if at_col < len(r)} - {""})
        if title in ("currency", "currency code", "ccy", "curr") and len(held) > 1 and (args.by or "").lower() != title:
            print("CAREFUL: these rows have several currencies (%s). Use --by %s or a --where for one of them" % (
                ", ".join(held[:6]), rows[at][1][at_col].strip()))
    if read.comma:
        print("numbers read with a decimal comma: 1.240,50 is 1240.50")
    elif DELIMITER.get(args.file) == ";" and any(re.search(r"\d,\d{3}(?!\d)", c) for c in cells) and not any("." in c for c in cells):
        print("CAREFUL: numbers such as %s were read as thousands, but may be decimals" % next(c for c in cells if "," in c))
    elif re.fullmatch(r"(\s*[-+]?\d{1,3}(\.\d{3})?\s*,)+", ",".join(cells) + ",") and any("." in c for c in cells) \
            and os.path.splitext(args.file)[1].lower() not in SHEETS:
        print("CAREFUL: numbers such as %s may be thousands, not decimals" % next(c for c in cells if "." in c))
    lines, odd, everything = [], [], []
    for key, members in groups.items():
        values = []
        for n, row in members:
            if (n, place) in FILLED.get(name, ()):
                continue  # an amount in a merged cell counts once
            value = number(read(get(row)))
            if value is not None:
                values.append(value)
            elif get(row):
                odd.append("row %d: %s" % (n, get(row)[:30]))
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
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--where", action="append", default=[], metavar="COND", help='for example "Status=Paid"')
    ap.add_argument("--sum", metavar="COLUMN", help="total, average, lowest and highest of this column")
    ap.add_argument("--by", metavar="COLUMN", help="one line per value of this column. For dates, Date:month or Date:year")
    ap.add_argument("--cols", metavar="A,B", help="columns to list")
    ap.add_argument("--sheet", metavar="NAME", help="sheet to use (default: the first with these columns)")
    ap.add_argument("--dates", choices=("day-first", "month-first"), help="how to read 03/06/2025, if the column does not show it")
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
    column_of = lambda c: [get(r, c) for _, r in rows[at + 1:] if get(r, c)]  # noqa: E731
    read = {c: reader(column_of(c), args.dates and args.dates.split("-")[0]) for c in place}
    ordered = [c for c, op, v in conditions if op != "~" and re.match(r"\d{4}-\d\d|\d{4}$", v)] + ([args.by] if period else [])
    for c in ordered:
        if read[c].unclear:
            sys.exit("table: %s holds dates such as %s, and it is not clear whether the day or the month comes first. Find out or ask, then "
                     "add --dates day-first or --dates month-first" % (c, read[c].unclear[0]))
    skipped = {}

    def fits(row):
        for c, op, v in conditions:
            result = holds(read[c](get(row, c)), op, v if op == "~" else read[c](v))
            if result is None and get(row, c):
                skipped.setdefault(c, []).append(get(row, c))
            if not result:
                return False
        return True
    totals, unsure = total_rows(rows[at + 1:], place[args.sum] if args.sum else None)
    body = [(n, row) for n, row in rows[at + 1:] if n not in totals and fits(row)]
    groups = {}
    for n, row in body:
        key = get(row, args.by) if args.by else ""
        if period:
            iso = read[args.by](key)
            key = iso[:period] if re.match(r"\d{4}-\d\d", iso) else "(no date)" if key else ""
        groups.setdefault(key or ("(empty)" if args.by else ""), []).append((n, row))
    most = args.max or (60 if args.by else 20)
    # Said first, so that it is not lost when the output is cut or filtered.
    cut = " | ONLY %d OF %d GROUPS SHOWN" % (most, len(groups)) if args.by and len(groups) > most else ""
    print("%s%d of %d rows match%s" % (name + ": " if name else "", len(body), len(rows) - at - 1 - len(totals), cut))
    for col, cells in skipped.items():
        print("NOT COMPARED, left out: %d cells in %s, such as %s" % (len(cells), col, ", ".join(list(dict.fromkeys(cells))[:3])))
    used = {place[c] for c in [c for c, _, _ in conditions] + ([args.by] if args.by else [])}
    filled = {n for n, _ in body for col in used if (n, col) in FILLED.get(name, ())}
    if filled:
        print("merged cells count for every row they cover: %d of these rows" % len(filled))
    if not body:
        for col in dict.fromkeys(c for c, _, _ in conditions):
            print("%s holds, for example: %s" % (col, ", ".join(list(dict.fromkeys(
                get(r, col) for _, r in rows[at + 1:] if get(r, col)))[:6])))
        return
    unseen = sum(n in HIDDEN.get(name, ()) for n, _ in body)
    if unseen:
        print("CAREFUL: %d of these rows are hidden in Excel, and are included here" % unseen)
    alike = {}
    for key in groups if args.by else ():
        alike.setdefault(" ".join(key.lower().split()), []).append(key)
    alike = [v for v in alike.values() if len(v) > 1]
    if alike:
        print("CAREFUL: some groups differ only in capitals or spaces: %s" % "; ".join(" / ".join(v[:4]) for v in alike[:5]))
    if "(empty)" in groups and len(groups) > 1:
        print("CAREFUL: %d rows have no %s. If the sheet writes it only once per block, the other groups are too low" % (len(groups["(empty)"]), args.by))
    if totals:
        print("left out: %d total or subtotal rows (%s)" % (len(totals), ", ".join(list(dict.fromkeys(totals.values()))[:5])))
    unsure = [unsure[n] for n, _ in body if n in unsure]
    if unsure:
        print("CAREFUL: counted like any other row, but by name they could be totals: %s" % ", ".join(unsure[:5]))
    if args.sum:
        if not add_up(args, name, rows, at, body, groups, read[args.sum], place[args.sum], period, most):
            return
    elif args.by:
        ranked = sorted(groups.items(), key=lambda kv: -len(kv[1]))
        for key, members in ranked[:most]:
            print("%s: %d rows" % (key, len(members)))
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
