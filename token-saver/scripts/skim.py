#!/usr/bin/env python3
"""Print a compact outline of a file, with line numbers, so you can read only
the ranges you need. Handles code, Markdown/text, CSV/TSV, JSON/JSONL; for any
other file it prints the size and the first and last 10 lines.
"""
import argparse
import ast
import csv
import json
import os
import re
import sys

WIDTH = 160
JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte"}
C_LIKE = {".java", ".cs", ".kt", ".kts", ".swift", ".scala", ".dart", ".php",
          ".c", ".h", ".cc", ".cpp", ".hpp"}
CODE = JS | C_LIKE | {".py", ".pyi", ".go", ".rs", ".rb", ".sh", ".bash", ".zsh"}
TEXT = {".md", ".markdown", ".mdx", ".txt", ".rst", ""}


def clip(text, width=WIDTH):
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[:width - 3] + "..."


def span(start, end=None):
    return "L%d-%d" % (start, end) if end and end > start else "L%d" % start


# ---------- code: each item is (depth, "Lx-y", text) ----------

def outline_python(text):
    tree = ast.parse(text)
    imports = sum(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(tree))
    items = []

    def visit(body, depth):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                word = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                sig = "%s %s(%s)" % (word, node.name, ast.unparse(node.args))
                if node.returns:
                    sig += " -> " + ast.unparse(node.returns)
                items.append((depth, span(node.lineno, node.end_lineno), sig))
                visit(node.body, depth + 1)
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases + [k.value for k in node.keywords])
                items.append((depth, span(node.lineno, node.end_lineno),
                              "class %s%s" % (node.name, "(%s)" % bases if bases else "")))
                visit(node.body, depth + 1)
            else:
                # Definitions inside if/try/with blocks stay at the same depth.
                for field in ("body", "orelse", "finalbody"):
                    visit(getattr(node, field, None) or [], depth)
                for handler in getattr(node, "handlers", []):
                    visit(handler.body, depth)

    visit(tree.body, 0)
    return imports, items


MODS = r"(?:(?:export|default|declare|public|private|protected|internal|static|final|abstract|async|override|open|sealed|virtual|readonly|partial|data|inline|extern|unsafe|suspend|synchronized|native|fileprivate|mutating|get|set|pub(?:\([^)]*\))?)\s+)*"
TYPES = r"(?:class|interface|enum|struct|trait|record|object|namespace|protocol|extension|impl|mod|union)"
NOT_CALLS = r"(?!(?:if|for|while|switch|catch|return|else|do|new|throw|await|using|lock|elseif|foreach|sizeof|typeof|function|super|this|case|delete|yield|match|when|guard)\b)"

PATTERNS = {
    "js": [
        MODS + TYPES + r"\s+[\w$]+",
        MODS + r"type\s+[\w$]+[^=]*=",
        MODS + r"function\s*\*?\s*[\w$]*\s*[<(]",
        r"(?:export\s+)?(?:const|let|var)\s+[\w$]+[^=]*=\s*(?:async\s*)?(?:function\b|(?:<[^>]*>\s*)?\([^)]*\)?[^=]*(?:=>|$)|[\w$]+\s*=>)",
        r"[\w$]+(?:\.[\w$]+)+\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[\w$]+\s*=>)",
        # Methods. Named so that plain calls can be told apart below.
        r"(?P<method>)" + MODS + r"\*?" + NOT_CALLS + r"[\w$#]+\s*(?:<[^>]*>)?\([^;]*(?:\{|[,(])\s*$",
    ],
    "go": [r"func\s+", r"type\s+\w+"],
    "rust": [MODS + TYPES + r"\b", MODS + r"(?:const\s+|async\s+|unsafe\s+)*fn\s+\w+", r"macro_rules!\s*\w+"],
    "ruby": [r"(?:class|module)\s+\w", r"def\s+\S+"],
    "shell": [r"(?:function\s+)?[\w:.-]+\s*\(\)\s*\{?", r"function\s+[\w:.-]+"],
    "c": [
        MODS + TYPES + r"\s+\w+(?!.*;\s*$)",
        MODS + r"(?:fun|func|function|def)\s+.*\(",
        # Return type and name, or a constructor with an access modifier.
        MODS + NOT_CALLS + r"[\w:<>\[\],.?*&~]+(?:\s*[*&]+\s*|\s+)(?:[\w:<>\[\],.?*&]+\s+)*[*&]*[\w:~]+\s*\([^;=]*$",
        r"(?:public|private|protected|internal)\s+\w+\s*\([^;]*$",
    ],
}
IMPORTS = {
    "js": r"\s*(?:import\b(?!\s*\()|(?:const|let|var)\s.*\brequire\()",
    "rust": r"\s*(?:pub\s+)?use\s", "ruby": r"\s*require", "shell": r"\s*(?:source|\.)\s",
    "c": r"\s*(?:import|using|use|package|#\s*include|require(?:_once)?|include(?:_once)?)\b",
}


def family(ext):
    if ext in JS:
        return "js"
    return {".go": "go", ".rs": "rust", ".rb": "ruby", ".sh": "shell",
            ".bash": "shell", ".zsh": "shell"}.get(ext, "c")


def outline_regex(text, ext):
    fam = family(ext)
    # Blank out block comments but keep their newlines, so line numbers hold.
    if fam not in ("ruby", "shell"):
        text = re.sub(r"(?m)^\s*/\*.*?\*/", lambda m: "\n" * m.group().count("\n"), text, flags=re.S)
    lines = text.split("\n")
    pattern = re.compile(r"(\s*)(?:%s)" % "|".join(PATTERNS[fam]))
    if fam == "go":
        single = len(re.findall(r'(?m)^import\s+(?:[\w.]+\s+)?"', text))
        blocks = re.findall(r"(?ms)^import\s*\((.*?)^\)", text)
        imports = single + sum(b.count('"') // 2 for b in blocks)
    else:
        imports = sum(bool(re.match(IMPORTS[fam], ln)) for ln in lines)
    found = []
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("//", "*", "#", "@")) or re.match(IMPORTS.get(fam, r"(?!)"), line):
            continue
        if ext in (".h", ".hpp"):  # headers hold declarations, so allow a trailing ';'
            line = re.sub(r";\s*$", "", line)
        m = pattern.match(line)
        if not m:
            continue
        sig, j = line.strip(), i
        while sig.count("(") > sig.count(")") and j + 1 < len(lines) and j - i < 12:
            j += 1
            sig += " " + lines[j].strip()
        if fam == "js" and m.group("method") is not None and (
                not sig.endswith("{") or re.search(r"(?:=>|\bfunction\b[^()]*\([^()]*\))\s*\{$", sig)):
            continue  # a call that spans lines or takes a callback, not a method
        sig = re.sub(r"\s*(?:\{|=>\s*\{?)\s*$", "", sig)
        found.append((len(m.group(1).expandtabs(4)), i + 1, sig))
    items, stack = [], []
    for n, (indent, line_no, sig) in enumerate(found):
        while stack and stack[-1] >= indent:
            stack.pop()
        items.append((len(stack), span(line_no), sig))
        stack.append(indent)
    return imports, items


def outline_code(text, ext):
    note = ""
    if ext in (".py", ".pyi"):
        try:
            imports, items = outline_python(text)
        except (SyntaxError, ValueError):
            note = " (does not parse, matched by pattern)"
            imports = len(re.findall(r"(?m)^\s*(?:import|from)\s", text))
            items = [(len(m.group(1).expandtabs(4)) // 4, span(text.count("\n", 0, m.start(2)) + 1), m.group(2))
                     for m in re.finditer(r"(?m)^([ \t]*)((?:async\s+def|def|class)\s+[^\n]*?):?[ \t]*$", text)]
    else:
        imports, items = outline_regex(text, ext)
    classes = sum(bool(re.match(MODS + TYPES + r"\b|type\s", t)) for _, _, t in items)
    return "imports: %d, types: %d, functions/methods: %d%s" % (
        imports, classes, len(items) - classes, note), items


# ---------- prose ----------

def outline_text(text):
    lines = text.split("\n")
    heads, fence = [], None
    start = 0
    if lines[0].strip() == "---":  # YAML front matter
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                start = i + 1
                break
    for i in range(start, len(lines)):
        line = lines[i]
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if mark:
            if fence is None:
                fence = mark.group(1)
            elif mark.group(1).startswith(fence):
                fence = None
            continue
        if fence:
            continue
        m = re.match(r"(#{1,6})\s+(.+)", line)
        if m:
            heads.append((len(m.group(1)) - 1, i, i + 1, line.strip()))
        elif (i > start and re.match(r"(=+|-{3,})\s*$", line) and lines[i - 1].strip()
              and not re.match(r"\s*([-*+>|#]|\d+\.)", lines[i - 1])
              and (i - start < 2 or not lines[i - 2].strip())):
            level = 0 if line[0] == "=" else 1
            heads.append((level, i - 1, i + 1, "#" * (level + 1) + " " + lines[i - 1].strip()))
    items = []
    if heads:
        for n, (depth, at, body, title) in enumerate(heads):
            end = heads[n + 1][1] if n + 1 < len(heads) else len(lines)
            while end > body and not lines[end - 1].strip():
                end -= 1
            first = next((ln for ln in lines[body:end] if ln.strip()), "")
            items.append((depth, span(at + 1, end), title + (" | " + clip(first, 90) if first else "")))
        return "headings: %d" % len(heads), items
    i = 0
    while i < len(lines):
        if lines[i].strip():
            j = i
            while j + 1 < len(lines) and lines[j + 1].strip():
                j += 1
            items.append((0, span(i + 1, j + 1), clip(lines[i], 110)))
            i = j
        i += 1
    return "no headings, paragraphs: %d" % len(items), items


# ---------- data ----------

def outline_csv(text, ext):
    csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))
    delim = "\t"
    if ext != ".tsv":
        first = text.split("\n", 1)[0]
        delim = max(",;\t|", key=first.count)
    lines = text.splitlines(keepends=True)
    reader = csv.reader(lines, delimiter=delim)
    header, count, samples, prev = None, 0, [], 0
    for row in reader:
        at, prev = prev + 1, reader.line_num
        if not row:
            continue
        if header is None:
            header = row
            continue
        count += 1
        if len(samples) < 3:
            samples.append((0, span(at, prev), clip("".join(lines[at - 1:prev]))))
    header = header or []
    items = [(0, "L1", "columns: " + clip(", ".join(header), 600))] + samples
    return "columns: %d, rows: %d (first row taken as the header)" % (len(header), count), items


def kind(value):
    if isinstance(value, dict):
        return "object{%s}" % clip(", ".join(value), 90)
    if isinstance(value, list):
        return "array[%d]" % len(value) + (" of " + kind(value[0]) if value else "")
    return clip(json.dumps(value, ensure_ascii=False), 60)


def rows_of(name, rows):
    keys = {}
    for row in rows:
        if isinstance(row, dict):
            for k in row:
                keys[k] = keys.get(k, 0) + 1
    items = []
    if keys:
        shown = ["%s%s" % (k, "" if n == len(rows) else "?") for k, n in keys.items()]
        items.append((0, "", "%s keys: %s" % (name, clip(", ".join(shown), 600))))
    for n, row in enumerate(rows[:3]):
        items.append((1, "", "%s[%d]: %s" % (name, n, clip(json.dumps(row, ensure_ascii=False)))))
    return items


def outline_json(text, ext):
    if ext in (".jsonl", ".ndjson"):
        rows = [json.loads(ln) for ln in text.split("\n") if ln.strip()]
        return "JSON lines, rows: %d" % len(rows), rows_of("row", rows)
    data = json.loads(text)
    if isinstance(data, list):
        return "JSON array, rows: %d" % len(data), rows_of("row", data)
    if not isinstance(data, dict):
        return "JSON value", [(0, "L1", kind(data))]
    # In indented JSON the top-level keys share the smallest indent.
    where, indent = {}, None
    for i, line in enumerate(text.split("\n"), 1):
        m = re.match(r'([ \t]+)("(?:[^"\\]|\\.)*")\s*:', line)
        if m:
            indent = m.group(1) if indent is None else indent
            if m.group(1) == indent:
                where.setdefault(json.loads(m.group(2)), i)
    items = [(0, "L%d" % where[k] if k in where else "", "%s: %s" % (k, kind(v))) for k, v in data.items()]
    lists = [(k, v) for k, v in data.items() if isinstance(v, list) and v]
    if lists:
        items += rows_of(*max(lists, key=lambda kv: len(kv[1])))
    return "JSON object, keys: %d" % len(data), items


def outline_other(text, limit):
    lines = text.split("\n")
    edge = max(1, min(10, (limit - 2) // 2))
    if len(lines) <= 2 * edge:
        picks = range(len(lines))
    else:
        picks = list(range(edge)) + list(range(len(lines) - edge, len(lines)))
    return "first and last %d lines" % edge, [(0, "L%d" % (i + 1), clip(lines[i])) for i in picks]


def fit(items, limit):
    """Drop the deepest levels first, then cut the tail."""
    total = len(items)
    while len(items) > limit and len({d for d, _, _ in items}) > 1:
        deepest = max(d for d, _, _ in items)
        kept = [it for it in items if it[0] < deepest]
        if len(kept) < limit // 3:  # too little left: fill the space instead
            break
        items = kept
    items = items[:limit]
    return items, total - len(items)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="file to outline")
    ap.add_argument("--max", type=int, default=60, metavar="N",
                    help="most lines to print (default: 60, minimum: 5)")
    args = ap.parse_args()
    limit = max(5, args.max)
    try:
        with open(args.file, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        sys.exit("skim: %s" % exc)
    if b"\x00" in data and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        print("%s | %d bytes | binary, not shown" % (args.file, len(data)))
        return
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text[:-1] if text.endswith("\n") else text
    ext = os.path.splitext(args.file)[1].lower()
    note = ""
    try:
        if not text:
            summary, items = "empty", []
        elif ext in CODE:
            summary, items = outline_code(text, ext)
        elif ext in (".csv", ".tsv"):
            summary, items = outline_csv(text, ext)
        elif ext in (".json", ".jsonl", ".ndjson"):
            summary, items = outline_json(text, ext)
        elif ext in TEXT:
            summary, items = outline_text(text)
        else:
            summary, items = outline_other(text, limit)
    except (ValueError, csv.Error, RecursionError) as exc:
        note = " (could not parse: %s)" % clip(exc, 80)
        summary, items = outline_other(text, limit)
    print("%s | %d lines | %d bytes" % (args.file, text.count("\n") + 1 if text else 0, len(data)))
    print(summary + note)
    room = limit - 2
    shown, omitted = fit(items, room if len(items) <= room else room - 1)
    for depth, where, body in shown:
        print("%s%s%s" % ("  " * depth, where + "  " if where else "", clip(body, 620)))
    if omitted:
        print("... %d entries omitted (raise --max to see more)" % omitted)


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
