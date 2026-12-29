#!/usr/bin/env python3
"""Print a compact outline of a file, with line numbers, so you can read only
the ranges you need. Handles code, Markdown/text, CSV/TSV, JSON/JSONL and
YAML/TOML/INI, and documents: Word, Excel, PowerPoint, PDF and Jupyter. For any
other file it prints the size and the first and last 10 lines.

  skim.py app.py                   outline of one file
  skim.py app.py --show parse      print only the function, class or section named parse
  skim.py report.docx --lines 40-90   print those lines of the text in a document
  skim.py report.docx --find "cost|price"   matching lines, with their section or sheet header
  skim.py reports/ --find "acme"   the same for every file in a folder
  skim.py src/                     map of a folder, one line per file
"""
import argparse
import ast
import csv
import faulthandler
import json
import os
import re
import subprocess
import sys
import warnings

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
from documents import DOCUMENTS, HIDDEN, MERGED, OLD, SHEETS, DocumentError  # noqa: E402
from count_tokens import read_text, walk  # noqa: E402

WIDTH = 160
JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte"}
C_LIKE = {".java", ".cs", ".kt", ".kts", ".swift", ".scala", ".dart", ".php",
          ".c", ".h", ".cc", ".cpp", ".hpp"}
CODE = JS | C_LIKE | {".py", ".pyi", ".go", ".rs", ".rb", ".sh", ".bash", ".zsh"}
CODE |= {".sql", ".css", ".scss", ".less", ".proto", ".graphql", ".gql", ".tf", ".hcl", ".lua", ".ex", ".exs", ".r", ".ps1", ".psm1", ".mk", ".dockerfile"}
NAMED = {"makefile": ".mk", "gnumakefile": ".mk", "dockerfile": ".dockerfile", "containerfile": ".dockerfile"}  # files without an extension
CONFIG = {".yaml", ".yml", ".toml", ".ini", ".cfg"}
TEXT = {".md", ".markdown", ".mdx", ".txt", ".rst", ""}


def ext_of(path):
    """The extension that tells how to read a file. A Makefile and a Dockerfile have none of their own."""
    return NAMED.get(os.path.basename(path).lower()) or os.path.splitext(path)[1].lower()


def clip(text, width=WIDTH):
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[:width - 3] + "..."


def span(start, end=None):
    return "L%d-%d" % (start, end) if end and end > start else "L%d" % start


# ---------- code: each item is (depth, "Lx-y", text) ----------

def outline_python(text):
    with warnings.catch_warnings():  # about odd escapes in the file, not about this script
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    imports = sum(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(tree))
    items = []

    def lines_of(node):
        """The span of a definition, decorators included. ast starts it at the def or class line."""
        return span(min([node.lineno] + [d.lineno for d in node.decorator_list]), node.end_lineno)

    def visit(body, depth):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                word = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                sig = "%s %s(%s)" % (word, node.name, ast.unparse(node.args))
                if node.returns:
                    sig += " -> " + ast.unparse(node.returns)
                items.append((depth, lines_of(node), sig))
                visit(node.body, depth + 1)
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases + [k.value for k in node.keywords])
                items.append((depth, lines_of(node),
                              "class %s%s" % (node.name, "(%s)" % bases if bases else "")))
                visit(node.body, depth + 1)
            else:
                # Definitions inside if/try/with blocks stay at the same depth.
                for field in ("body", "orelse", "finalbody"):
                    visit(getattr(node, field, None) or [], depth)
                for part in getattr(node, "handlers", []) + getattr(node, "cases", []):
                    visit(part.body, depth)

    visit(tree.body, 0)
    return imports, items


MODS = (r"(?:(?:export|default|declare|public|private|protected|internal|static|final|abstract|async|override|open|sealed|"
        r"virtual|readonly|partial|data|inline|extern|unsafe|suspend|synchronized|"
        r"native|fileprivate|mutating|get|set|operator|infix|tailrec|external|annotation|value|inner|actual|expect|"
        r"strictfp|pub(?:\([^)]*\))?)\s+)*")
TYPES = r"(?:class|@?interface|enum|struct|trait|record|object|namespace|protocol|extension|impl|mod|union)"
NOT_CALLS = r"(?!(?:if|for|while|switch|catch|return|else|do|new|throw|await|using|lock|elseif|foreach|sizeof|typeof|function|super|this|case|delete|yield|assert|goto|match|when|guard)\b)"

PATTERNS = {
    "js": [
        MODS + TYPES + r"\s+[\w$]+",
        MODS + r"type\s+[\w$]+[^=]*=",
        MODS + r"function\s*\*?\s*[\w$]*\s*[<(]",
        r"(?:export\s+)?(?:const|let|var)\s+[\w$]+[^=]*=\s*(?:async\s*)?(?:function\b|(?:<[^>]*>\s*)?\([^)]*\)?[^=]*(?:=>|$)|[\w$]+\s*=>)",
        r"[\w$]+(?:\.[\w$]+)+\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[\w$]+\s*=>)",
        # Methods and getters on one line, then arrow functions kept in a class or object.
        MODS + r"\*?" + NOT_CALLS + r"[\w$#]+\s*(?:<[^>]*>)?\([^;{}]*\)(?:\s*:\s*[^={]+)?\s*\{.*\}\s*,?$",
        MODS + r"[\w$#]+\s*(?::[^=]+)?=\s*(?:async\s*)?\([^)]*\)[^=;]*=>\s*\{",
        # Methods. Named so that plain calls can be told apart below.
        r"(?P<method>)" + MODS + r"\*?" + NOT_CALLS + r"[\w$#]+\s*(?:<[^>]*>)?\([^;]*(?:\{|[,(])\s*$",
    ],
    "go": [r"func\s+", r"type\s+\w+"],
    "rust": [MODS + TYPES + r"\b", MODS + r"(?:const\s+|async\s+|unsafe\s+|extern\s+(?:\"[^\"]*\"\s+)?)*fn\s+\w+", r"macro_rules!\s*\w+"],
    "ruby": [r"(?:class|module)\s+\w", r"def\s+\S+"],
    "shell": [r"(?:function\s+)?[\w:.-]+\s*\(\)\s*\{?", r"function\s+[\w:.-]+"],
    "c": [
        MODS + TYPES + r"\s+\w+(?!.*;\s*$)",
        MODS + r"(?:fun|func|function|def)\s+.*\(",
        # Return type and name, or a constructor with an access modifier.
        MODS + NOT_CALLS + r"[\w:<>\[\],.?*&~]+(?:\s*[*&]+\s*|\s+)(?:[\w:<>\[\],.?*&]+\s+)*[*&]*[\w:~]+\s*\([^;=]*$",
        r"(?:public|private|protected|internal)\s+\w+\s*\([^;]*$",
    ],
    ".sql": [r"(?i:create|alter)\s+(?i:(?:or\s+replace|temp|temporary|unique|materialized|external|global|local|recursive)\s+)*"
             r"(?i:table|view|function|procedure|trigger|index|type|schema|sequence|database|policy|role)\b.*"],
    ".css": [r"@(?:media|supports|keyframes|layer|container|mixin|function|include|font-face|page)\b[^;]*\{", r"[^\s@/*}{;][^;{}]*\{", r"[^\s@/*}{;][^;{}]*,\s*$"],
    ".proto": [r"(?:message|service|enum|extend|oneof)\s+\w+", r"rpc\s+\w+"],
    ".graphql": [r"(?:extend\s+)?(?:type|interface|input|enum|union|scalar|directive|schema|query|mutation|subscription|fragment)\b[^{]*"],
    ".tf": [r"(?:resource|data|variable|output|module|provider|locals|terraform|moved|import|check)\b[^{=]*\{"],
    ".lua": [r"(?:local\s+)?function\s+[\w.:]+", r"(?:local\s+)?[\w.]+\s*=\s*function\b"],
    ".ex": [r"(?:defmodule|defprotocol|defimpl|defp?|defmacrop?|defstruct|describe|test)\s+\S"],
    ".r": [r"[\w.]+\s*(?:<-|=)\s*function\b"],
    ".ps1": [r"(?i:function|filter|class|enum)\s+[\w:-]+"],
    ".mk": [r"[^\s#:=.][^:=#]*::?(?!=)", r"(?:define|include)\s"],
    ".dockerfile": [r"(?i:from|entrypoint|cmd|expose|arg|workdir|copy|run)\s"],
}
SAME = {".psm1": ".ps1", ".scss": ".css", ".less": ".css", ".gql": ".graphql", ".hcl": ".tf", ".exs": ".ex"}
DASHES, HASHES = (".sql", ".lua"), (".tf", ".ex", ".r", ".ps1", ".psm1", ".mk", ".dockerfile", ".graphql")  # how comments start
IMPORTS = {
    "js": r"\s*(?:import\b(?!\s*\()|(?:const|let|var)\s.*\brequire\()",
    "rust": r"\s*(?:pub\s+)?use\s", "ruby": r"\s*require", "shell": r"\s*(?:source|\.)\s",
    "c": r"\s*(?:import|using|use|package|#\s*include|require(?:_once)?|include(?:_once)?)\b",
}


def family(ext):
    if ext in JS:
        return "js"
    return {".go": "go", ".rs": "rust", ".rb": "ruby", ".sh": "shell",
            ".bash": "shell", ".zsh": "shell"}.get(ext) or (SAME.get(ext, ext) if SAME.get(ext, ext) in PATTERNS else "c")


def closing_line(lines, start, body, fam):
    """Line number of the '}' or 'end' that lines up with lines[start]."""
    indent = re.match(r"\s*", lines[start]).group()
    close = re.compile(re.escape(indent) + (r"end\b" if fam in ("ruby", ".lua", ".ex") else r"\)" if fam == ".sql" else r"\}"))
    for n in range(body + 1, len(lines)):
        if close.match(lines[n]):
            return n + 1
    return body + 1


def marker_end(text, at, ext):
    """Where a decorator, annotation or attribute such as @Get("/x") or #[test] ends, or None if there is none at `at`."""
    if ext == ".cs":
        sign = r"\[(?!\s*(?:assembly|module)\s*:)"
    elif ext in (".c", ".h", ".cc", ".cpp", ".hpp"):
        sign = r"\[(?=\[)"
    elif ext in (".rs", ".php"):
        sign = r"#\["
    else:
        sign = r"@(?!(?:file:|interface\b))(?:[\w$]+(?:[.:][\w$]+)*|(?=\())"
    m = re.compile(sign).match(text, at)
    if not m:
        return None
    i, depth = m.end(), m.group().count("[")
    if not depth and text[i:i + 1] != "(":
        return i
    # Find the bracket that closes it. Brackets in strings and comments do not count, and a Rust ' is not a quote.
    token = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`|" +
                       ("" if ext == ".rs" else r"'(?:\\.|[^'\\\n])*'|") + r"[()\[\]{}]", re.S)
    for t in token.finditer(text, i, i + 50000):
        depth += (t.group() in "([{") - (t.group() in ")]}")
        if depth == 0:
            return t.end()
    return None


def find_markers(text, ext):
    """{line: (first line of its markers, column after those on the line itself)}, counted from 0."""
    found, done = {}, 0
    gap = re.compile(r"(?:\s+|//[^\n]*|/\*.*?\*/)*", re.S)
    for m in re.finditer(r"(?m)^[ \t]*(?=[@#\[])", text):
        if m.end() < done:
            continue
        at, end = m.end(), marker_end(text, m.end(), ext)
        while end is not None:
            at = gap.match(text, end).end()
            done, end = at, marker_end(text, at, ext)
        if at > m.end():
            line = text.count("\n", 0, at)
            found[line] = (text.count("\n", 0, m.end()), at - text.rfind("\n", 0, at) - 1)
    return found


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
        imports = sum(bool(re.match(IMPORTS.get(fam, r"(?!)"), ln)) for ln in lines)
    markers = {} if fam in ("go", "ruby", "shell") or fam[0] == "." else find_markers(text, ext)
    found, used = [], -1
    for i, line in enumerate(lines):
        if i <= used:
            continue  # part of a list of selectors
        first, column = markers.get(i, (i, 0))
        if line[:column].strip():  # @Test fun a() on one line
            line = re.match(r"\s*", line).group() + line[column:]
        comment = (("--",) if fam in DASHES else ("#",) if fam in HASHES else ("//", "/*") if fam[0] == "."
                   else ("//", "*", "#", "@"))
        if line.lstrip().startswith(comment) or re.match(IMPORTS.get(fam, r"(?!)"), line):
            continue
        if ext in (".h", ".hpp", ".java", ".cs"):  # these hold declarations, so allow a trailing ';'
            line = re.sub(r";\s*$", "", line)
        m = pattern.match(line)
        if not m:
            continue
        sig, j = line.strip(), i
        while sig.count("(") > sig.count(")") and j + 1 < len(lines) and j - i < 12:
            j += 1
            sig += " " + lines[j].strip()
        if fam == ".css":
            while sig.endswith(",") and j + 1 < len(lines) and j - i < 200:
                j += 1
                sig += " " + lines[j].strip()
            if "{" not in sig:
                continue  # a value that spans lines
            used = j
        if fam == "js" and m.group("method") is not None and (
                not sig.endswith("{") or re.search(r"(?:=>|\bfunction\b[^()]*\([^()]*\))\s*\{$", sig)):
            continue  # a call that spans lines or takes a callback, not a method
        sig = re.sub(r"\s*(?:\{|=>\s*\{?)\s*$", "", sig)
        opens = lines[j].rstrip().endswith("{") or (j + 1 < len(lines) and lines[j + 1].strip() == "{")
        if fam in (".mk", ".dockerfile"):  # up to the next line that starts at the margin
            end = next((k for k in range(j + 1, len(lines)) if re.match(r"[^\s#]", lines[k]) and not lines[k - 1].endswith("\\")), len(lines))
            while end > j + 1 and not lines[end - 1].strip():
                end -= 1
        elif fam == ".sql":  # up to the semicolon, or the closing $$ of a function
            text_to = r"\$\w*\$.*\$\w*\$|;\s*(?:--.*)?$"
            body = next((k for k in range(i, min(len(lines), i + 60)) if re.search(r"\$\w*\$", lines[k]) or lines[k].rstrip().endswith(";")), None) \
                if re.search(r"(?i)\b(?:function|procedure)\b", sig) else None
            body = body if body is not None and re.search(r"\$\w*\$", lines[body]) else None
            end = next((k for k in range(i, len(lines)) if (re.search(r"\$\w*\$", lines[k]) and (k > body or re.search(text_to, lines[k]))
                                                          if body is not None else lines[k].rstrip().endswith(";"))), i) + 1
        else:
            block = fam == "ruby" or fam == ".lua" and not re.search(r"\bend\s*[;)]?\s*$", lines[j]) or fam == ".ex" and re.search(r"\bdo\s*$", lines[j])
            end = closing_line(lines, i, j, fam) if opens or block else j + 1
        found.append((len(m.group(1).expandtabs(4)), first + 1, sig, end))
    items, stack = [], []
    for indent, line_no, sig, end in found:
        while stack and stack[-1] >= indent:
            stack.pop()
        items.append((len(stack), span(line_no, end), sig))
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
    if family(ext)[0] == "." and ext not in (".py", ".pyi"):
        return "definitions: %d" % len(items), items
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
            first = next((ln for ln in lines[body:end] if ln.strip() and not re.match(r"\s*(```|~~~)", ln)), "")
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

def outline_html(text):
    """Headings, scripts, forms and parts with an id, by line."""
    items, unclosed = [], set()
    for m in re.finditer(r"(?is)<(h[1-6])\b[^>]*>(.*?)</\1\s*>|<(script|style|form|table|main|nav|section|article|template)\b([^>]*)>|<title[^>]*>(.*?)</title>",
                         re.sub(r"(?s)<!--.*?-->", lambda c: "\n" * c.group().count("\n"), text)):
        at = text.count("\n", 0, m.start()) + 1
        if m.group(1):
            items.append((int(m.group(1)[1]) - 1, span(at), "#" * int(m.group(1)[1]) + " " + clip(re.sub(r"<[^>]+>", "", m.group(2)), 120)))
        elif m.group(3):
            tag = m.group(3).lower()
            close = re.compile(r"(?i)</%s\s*>" % tag).search(text, m.end()) if tag not in unclosed else None
            if not close:
                unclosed.add(tag)
            end = text.count("\n", 0, close.end()) + 1 if close and tag in ("script", "style", "form", "table") else None
            items.append((0, span(at, end), "<%s%s>" % (m.group(3), clip(m.group(4), 90) and " " + clip(m.group(4), 90))))
        else:
            items.append((0, span(at), "title: " + clip(m.group(5), 120)))
    return "HTML parts: %d" % len(items), items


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


def outline_sheets(text):
    lines, items = text.split("\n"), []
    starts = [i for i, ln in enumerate(lines) if ln.startswith("# Sheet: ")]
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        rows = [k for k in range(i + 1, end) if re.match(r"\d+: ", lines[k])]
        notes = [k for k in range(i + 1, end) if lines[k].startswith("- ")]
        items.append((0, span(i + 1, rows[-1] + 1 if rows else None), "%s | %d rows" % (lines[i], len(rows))))
        items += [(1, span(k + 1), clip(lines[k], 300 if k == rows[0] else WIDTH)) for k in rows[:4]]
        items += [(1, span(k + 1), clip(lines[k], WIDTH)) for k in notes[:4]]
        if len(notes) > 4:
            items.append((1, span(notes[4] + 1, notes[-1] + 1), "- %d more notes" % (len(notes) - 4)))
    return "sheets: %d (each line starts with its row number)" % len(starts), items


def outline_config(text, ext):
    """Keys and sections of YAML, TOML and INI, matched by line."""
    lines, items = text.split("\n"), []
    stack, block, section = [], None, False
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith(("#", ";")):
            continue
        indent = len(line) - len(line.lstrip())
        if block is not None and indent > block:
            continue  # inside a YAML block scalar
        block = None
        if ext in (".yaml", ".yml"):
            m = re.match(r"\s*(?:- )?([\w.$/\"'-][^:#]*):(?:\s+(.*))?$", line)
            if not m:
                continue
            if re.match(r"[|>][+-]?\d?\s*$", m.group(2) or ""):
                block = indent
            while stack and stack[-1] >= indent:
                stack.pop()
            items.append([len(stack), i + 1, clip(line, 90)])
            stack.append(indent)
        elif line.startswith("["):
            section = True
            items.append([0, i + 1, clip(line, 90)])
        elif re.match(r"[\w.\"'-][^=:]*[=:]", line):
            items.append([int(section), i + 1, clip(line, 90)])
    out = []
    for n, (depth, at, body) in enumerate(items):
        end = next((it[1] - 1 for it in items[n + 1:] if it[0] <= depth), len(lines))
        while end > at and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1
        out.append((depth, span(at, end), body))
    return "keys: %d" % len(out), out


def outline_other(text, limit):
    lines = text.split("\n")
    edge = max(1, min(10, (limit - 2) // 2))
    if len(lines) <= 2 * edge:
        picks = range(len(lines))
    else:
        picks = list(range(edge)) + list(range(len(lines) - edge, len(lines)))
    return "first and last %d lines" % edge, [(0, "L%d" % (i + 1), clip(lines[i])) for i in picks]


def fit(items, limit, headings=False):
    """Drop the deepest levels first, then cut the tail. Headings are only cut
    in the middle of a level when hardly any would be left."""
    total = len(items)
    while len(items) > limit and len({d for d, _, _ in items}) > 1:
        deepest = max(d for d, _, _ in items)
        kept = [it for it in items if it[0] < deepest]
        if len(kept) < (5 if headings else limit // 3):  # too little left: fill the space instead
            break
        items = kept
    items = items[:limit]
    return items, total - len(items)


def describe_pages(text, items):
    """Say what is on each PDF page: its section titles, or its first line that is not a running header."""
    lines, out = text.split("\n"), []
    plain = lambda s: re.sub(r"\d+", "0", s.strip().lower())  # noqa: E731
    pages = [[int(n) for n in re.findall(r"\d+", w)] for _, w, _ in items]
    seen = {}
    for p in pages:
        for key in {plain(ln) for ln in lines[p[0]:p[-1]]}:
            seen[key] = seen.get(key, 0) + 1
    for (depth, where, label), p in zip(items, pages):
        own = [ln.strip() for ln in lines[p[0]:p[-1]] if ln.strip() and seen[plain(ln)] < max(3, len(pages) / 3)]
        titles = [ln for ln in own if len(ln) < 120 and NUMBERED.match(ln)][:4]
        about = "; ".join(clip(t, 60) for t in titles) if titles else clip(own[0], 90) if own else ""
        out.append((depth, where, label.split(" | ")[0] + (" | " + about if about else "")))
    return out


def outline(text, ext, limit):
    """Return (summary, items) for any text file."""
    try:
        if ext in (".html", ".htm") and text:
            found = outline_html(text)
            if found[1]:
                return found
        if not text:
            return "empty", []
        if ext in SHEETS:
            return outline_sheets(text)
        if ext in DOCUMENTS:
            summary, items = outline_text(text)
            if ext == ".pdf":
                items = describe_pages(text, items)
            bare = re.findall(r"(?m)^#+ Page (\d+).*\n\n\(no text on this page", text)
            if bare:
                summary += " | pages without text, maybe scans: %s%s" % (
                    ", ".join(bare[:20]), " and %d more" % (len(bare) - 20) if len(bare) > 20 else "")
            return summary, items
        if ext in CODE:
            return outline_code(text, ext)
        if ext in (".csv", ".tsv"):
            return outline_csv(text, ext)
        if ext in (".json", ".jsonl", ".ndjson"):
            return outline_json(text, ext)
        if ext in CONFIG:
            return outline_config(text, ext)
        if ext in TEXT:
            return outline_text(text)
        return outline_other(text, limit)
    except (ValueError, csv.Error, RecursionError) as exc:
        summary, items = outline_other(text, limit)
        return summary + " (could not parse: %s)" % clip(exc, 80), items


def load(path):
    text = read_text(path)
    return text[:-1] if text.endswith("\n") else text


def name_of(label):
    """'def run(self, x)' -> 'run', 'app.use = function' -> 'app.use', '## Setup | ...' -> 'Setup'."""
    if label.startswith("#"):
        return label.split(" | ")[0].lstrip("# ")
    m = re.match(r"func\s*\([^)]*\)\s*(\w+)", label)  # Go method
    if m:
        return m.group(1)
    m = re.match(r"(?:(?:export|const|let|var)\s+)*([\w$.]+)\s*(?::[^=]*)?=", label)
    if m:
        return m.group(1)
    m = re.search(TYPES + r"\s+([\w$.:]+)", label.split("(")[0])
    if m:
        return m.group(1)
    words = re.findall(r"[\w$.:~!?-]+", re.split(r"[(<{=]", label)[0])
    return words[-1].strip(":\"'") if words else label


def attachments(lines, ext):
    """{line number: [(line number, text)]} of what belongs to a line but is listed elsewhere:
    the comments on a row of a sheet, the notes and comments of a Word paragraph, the comments on a slide."""
    out, rows, hidden, notes, part, on_slide, spans = {}, {}, (), {}, "", [], {}
    if ext not in SHEETS | {".docx", ".docm", ".pptx", ".pptm"}:
        return out
    for n, line in enumerate(lines, 1):
        if line.startswith("# "):
            part, rows, on_slide = line[2:], {}, []
            name = re.sub(r"^Sheet: | \(hidden\)$", "", part)
            hidden, spans = HIDDEN.get(name, ()) if ext in SHEETS else (), {}
            for _, start, end in MERGED.get(name, ()) if ext in SHEETS else ():
                for k in range(start, min(end, start + 1000) + 1):
                    spans.setdefault(k, []).append((start, end))
        elif ext in SHEETS:
            row = re.match(r"(\d+): |- (?:Comment on|Link in) \$?[A-Z]+\$?(\d+)", line)
            if row and row.group(1):
                rows[int(row.group(1))] = n
                if int(row.group(1)) in hidden:
                    out[n] = [(0, "(this row is hidden in Excel)")]
                for start, end in spans.get(int(row.group(1)), ()):
                    out.setdefault(n, []).append((0, "(a cell here is merged down to row %d, so it counts for those rows too)" % end if start == int(row.group(1))
                                                  else "(a cell here is merged with row %d, which holds its value)" % start))
            elif row and int(row.group(2)) in rows:
                out.setdefault(rows[int(row.group(2))], []).append((n, line))
        elif ext in (".pptx", ".pptm"):
            on_slide.append(n)
            if line.startswith("Comment: "):
                for k in on_slide:
                    out.setdefault(k, []).append((n, line))
        elif part in ("Footnotes", "Endnotes", "Comments"):
            m = re.match(r"- \[(-?\d+)\] ", line)
            if m:
                notes[{"F": "note ", "E": "endnote ", "C": "comment "}[part[0]] + m.group(1)] = (n, line)
    for n, line in enumerate(lines, 1) if notes else []:
        found = [notes[k] for k in re.findall(r"\[((?:note|endnote|comment) -?\d+)\]", line) if k in notes]
        if found:
            out[n] = found
    return out


def print_attached(lines, ext, printed):
    """After a range or a section: the comments and notes that belong to it but lie outside it."""
    all_of = attachments(lines, ext)
    more = sorted({a for n in printed for a in all_of.get(n, ()) if a[0] and a[0] not in printed})
    if more:
        print("Comments and notes on these lines:")
    for n, line in more[:30]:
        print("%d\t%s" % (n, clip(line, 700)))
    if len(more) > 30:
        print("... %d more, from L%d on" % (len(more) - 30, more[30][0]))


def show(path, text, ext, name):
    """Print the source of every item whose name matches, with line numbers."""
    summary, items = outline(text, ext, 60)
    items = [(d, [int(n) for n in re.findall(r"\d+", w)], t) for d, w, t in items if w]
    want = name.lower()
    if ext in DOCUMENTS:  # "Page 4: Costs" answers to all of it, "Page 4" and "Costs"
        named = []
        for it in items:
            full = name_of(it[2]).lower()
            head, _, rest = full.partition(": ")
            named.append((want if want in (head, rest) else full, it))
    elif ext in CONFIG:
        named = [(re.split(r"\s*[:=]", it[2].lstrip("- "))[0].strip("[]\"' ").lower(), it) for it in items]
    else:
        named = [(name_of(it[2]).lower(), it) for it in items]
    hits = [it for n, it in named if n == want or re.split(r"[.:]+", n)[-1] == want]
    hits = hits or [it for n, it in named if want in n]
    if not hits:
        sys.exit("skim: nothing named %r in %s. Run without --show to see the outline." % (name, path))
    if len(hits) > 5:
        print("%d matches for %r, use a longer name or read a range:" % (len(hits), name))
        for _, where, label in hits[:40]:
            print("%s  %s" % (span(where[0], where[-1]), clip(label)))
        return
    lines, done, printed = text.split("\n"), 0, set()
    for depth, where, label in hits:
        start, end = where[0], where[-1]
        if ext in TEXT or ext in DOCUMENTS:  # a section includes its subsections
            later = [it for it in items if it[1][0] > start and it[0] <= depth]
            end = later[0][1][0] - 1 if later else len(lines)
            while end > start and not lines[end - 1].strip():
                end -= 1
        if end <= done:
            continue  # already printed as part of its parent
        print("%s:%d-%d" % (path, start, end))
        for n in range(start, end + 1):
            print("%d\t%s" % (n, lines[n - 1]))
        printed.update(range(start, end + 1))
        done = end
    print_attached(lines, ext, printed)


def around(line, match, width):
    """The part of a long line around a match."""
    line = line.rstrip()
    if len(line) <= width:
        return line
    start = max(0, min(match.start() - width // 3, len(line) - width))
    return ("..." if start else "") + line[start:start + width] + ("..." if start + width < len(line) else "")


def alternatives(pattern):
    """Split "a|b(c|d)" into its top-level parts, as compiled patterns."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            i += 1
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append(pattern[start:i])
            start = i + 1
        i += 1
    out = []
    for part in parts + [pattern[start:]]:
        try:
            out.append((part, re.compile(part, re.I)))
        except re.error:
            return []
    return [p for p in out if p[0]]


def rarest(found, pattern, limit):
    """With too many matches, keep the lines that hold the rarest terms. Returns (lines, note)."""
    terms = alternatives(pattern)
    hits = [[bool(rx.search(f[4])) for _, rx in terms] for f in found]
    totals = [sum(col) for col in zip(*hits)]
    # A line is worth more when it holds several terms, and rare ones count most.
    score = [sum(1.0 / n for h, n in zip(row, totals) if h) for row in hits]
    # Among equals, prefer lines that are mostly the term: headings, table rows, short facts.
    order = sorted(range(len(found)), key=lambda i: (-score[i], len(found[i][4]) - len(found[i][5].group()), i))[:limit]
    common = [i for i in order if score[i] < 0.1 * score[order[0]]]
    best = sorted(set(order) - set(common[5:] if len(found) > 3 * limit else []))
    note = ", ".join("%s: %d" % (t, n) for (t, _), n in zip(terms, totals)) if len(terms) > 1 else ""
    return [found[i] for i in best], note


# Section titles in text that has no heading marks, such as PDF: "3.2 Costs", "[7.1.0] (2021-05-21)", "Article 4".
NUMBERED = re.compile(r"\s*(?:[\[(]?v?\d+(?:\.\d+)+(?:[-\w.]*)[\])]?(?:\s+[A-Z(\[].{0,70})?|\d{1,2}\.?\s+[A-Z][^.;:]{2,60}|"
                      r"(?i:chapter|section|part|article|clause|appendix|schedule)\s+(?:\d|[A-Z]\b).{0,70})\s*$")


def across(line, after):
    """A wrapped line joined to the next one, with a split word put back together."""
    if re.search(r"[a-z]-$", line) and re.match(r"\s*[a-z]", after):
        return line[:-1] + after.lstrip()
    return line.rstrip() + " " + after.lstrip()


def find(target, pattern, limit):
    """Print the lines that match, under the heading they belong to."""
    try:
        wanted = re.compile(pattern, re.I)
    except re.error:
        pattern = re.escape(pattern)
        wanted = re.compile(pattern, re.I)
    found, unread, texts, attached = [], [], {}, {}
    for path in walk(target) if os.path.isdir(target) else [target]:
        ext = ext_of(path)
        try:
            lines = load(path).split("\n")
        except (ValueError, OSError) as exc:
            if not os.path.isdir(target):
                sys.exit("skim: %s: %s" % (path, exc if isinstance(exc, (DocumentError, OSError)) else "binary file"))
            if ext in DOCUMENTS:
                unread.append("%s: %s" % (path, exc))
            continue
        attached[path] = attachments(lines, ext)
        head, header, fresh, title = "", "", False, ""
        for n, line in enumerate(lines, 1):
            if (ext in DOCUMENTS or ext in TEXT) and re.match(r"#{1,6} ", line):
                head, header = "L%d %s" % (n, line), ""
                fresh = ext in SHEETS
            elif fresh and line.strip():
                header, fresh = line, False  # the first row names the columns
            elif ext == ".pdf" and len(line) < 120 and NUMBERED.match(line):
                title = "L%d %s" % (n, line.strip())
            m = wanted.search(line)
            after = lines[n] if n < len(lines) else ""
            if not m and line.strip() and after.strip() and ext in TEXT | {".pdf"}:
                # The term may be split over a line break. Leave it if the next line has it alone.
                joined = across(line, after)
                m = wanted.search(joined)
                if m and (m.end() <= len(line.rstrip()) or wanted.search(after)):
                    m = None
                line = joined if m else line
            if m:
                if ext == ".pdf":
                    texts[path] = lines
                where = head + (" > under " + title if title and not title.startswith("L%d " % n) else "")
                found.append((path, where, header if header != line else "", n, line, m))
    if not found and "\\|" in pattern:  # written the way grep wants it
        return find(target, pattern.replace("\\|", "|"), limit)
    width = 700 if len(found) <= 5 else 200
    last, shown, note, done = None, found, "", 0
    if len(found) > limit:
        shown, note = rarest(found, pattern, limit)
    told = {(f[0], f[3]) for f in shown}  # lines that are printed anyway
    for path, head, header, n, line, m in shown:
        if (path, head) != last:
            if not last or path != last[0]:
                print(path)
            if head and not head.startswith("L%d " % n):
                print("%s%s" % (clip(head), " | columns: " + clip(header, 300) if header else ""))
            if not last or path != last[0]:
                done = 0
            last = (path, head)
        if path in texts and len(found) <= 8:  # PDF lines are short, so add the ones around it
            for k in range(max(done + 1, n - 1), min(n + 1, len(texts[path])) + 1):
                near = texts[path][k - 1]
                if near.strip() and not near.startswith("#"):
                    print("  L%d  %s" % (k, clip(near, 300)))
                done = k
            continue
        print("  L%d  %s" % (n, around(line, m, width)))
        for k, extra in attached[path].get(n, ()):
            if (path, k) not in told or not k:
                told.add((path, k))
                print("    %s%s" % ("L%d  " % k if k else "", clip(extra, 300)))
    if len(found) > limit:
        print("... best %d of %d matching lines%s. Narrow the pattern or raise --max for the rest."
              % (len(shown), len(found), " (%s)" % note if note else ""))
    for note in unread:
        print("not searched: %s" % note)
    if not found:
        print("no match for %r. Run without --find to see the outline." % pattern)


try:
    SECONDS = int(os.environ.get("LLM_TOKEN_OPTIMIZER_SECONDS") or 45)  # for a search with a pattern that may never end
except ValueError:
    SECONDS = 45


def may_hang(pattern):
    """Whether a pattern could take forever: a repeated group, or three or more parts of any length."""
    return bool(re.search(r"\)(?:[*+]|\{\d*,)", pattern)) or len(re.findall(r"(?<!\\)(?:[*+]|\{\d*,\d*\})", pattern)) > 2


def find_in_time():
    """Run the same search in a second process, because Python cannot stop a slow pattern but can stop a process."""
    try:
        done = subprocess.run([sys.executable, os.path.abspath(__file__)] + sys.argv[1:], timeout=SECONDS,
                              env=dict(os.environ, LLM_TOKEN_OPTIMIZER_TIMED="1"))
    except subprocess.TimeoutExpired:
        sys.exit("skim: stopped after %d seconds. Use a simpler pattern, without repeats inside repeats such as (a+)+" % SECONDS)
    sys.exit(done.returncode)


def folder_map(root, limit):
    rows, skipped = [], 0
    for path in walk(root):
        ext = ext_of(path)
        try:
            text = load(path)
        except (ValueError, OSError):
            skipped += 1
            continue
        names = []
        if ext in CODE | CONFIG | DOCUMENTS or ext in TEXT - {""}:
            _, items = outline(text, ext, 60)
            top = min((d for d, _, _ in items), default=0)
            if ext in CONFIG:
                names = [re.split(r"\s*[:=]", t)[0] for d, _, t in items if d == top]
            elif ext in CODE or items and items[0][2].startswith("#"):
                if len([1 for d, _, _ in items if d == top]) == 1 and ext not in CODE:
                    top += 1  # a lone document title says little, list its sections
                names = [name_of(t) for d, _, t in items if d == top]
        rows.append((text.count("\n") + 1 if text else 0, os.path.relpath(path, root), names))
    room = max(1, limit - 2)
    kept = sorted(sorted(rows, key=lambda r: (-r[0], r[1]))[:room], key=lambda r: r[1])
    print("%s | %d files | %d lines%s" % (root, len(rows), sum(r[0] for r in rows),
                                          " | %d binary or unreadable skipped" % skipped if skipped else ""))
    for count, name, names in kept:
        print("%s | %d%s" % (name, count, " | " + clip(", ".join(dict.fromkeys(names)), 140) if names else ""))
    if len(rows) > len(kept):
        print("... %d smaller files omitted (raise --max to see more)" % (len(rows) - len(kept)))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="file to outline, or a folder to map")
    ap.add_argument("--max", type=int, metavar="N",
                    help="most lines to print (default: 60, or 15 with --find)")
    ap.add_argument("--show", metavar="NAME",
                    help="print the source of the function, class, key or section with this name")
    ap.add_argument("--lines", metavar="A-B", help="print these lines, as numbered in the outline")
    ap.add_argument("--find", metavar="PATTERN", help="print matching lines (regular expression, any case)")
    args = ap.parse_args()
    if args.lines and not re.fullmatch(r"\d+(-\d+)?", args.lines):
        ap.error("--lines takes a range such as 40-90")
    limit = max(5, args.max or (15 if args.find else 60))
    if args.find:
        if may_hang(args.find):
            if not os.environ.get("LLM_TOKEN_OPTIMIZER_TIMED"):
                return find_in_time()
            # Ends this process even if the first one was killed and nobody is left to stop it.
            faulthandler.dump_traceback_later(SECONDS + 2, exit=True, file=open(os.devnull, "w"))
        return find(args.file, args.find, limit)
    if os.path.isdir(args.file):
        if args.show or args.lines:
            ap.error("--show and --lines need a file, not a folder")
        return folder_map(args.file, limit)
    try:
        size = os.path.getsize(args.file)
        text = load(args.file)
    except OSError as exc:
        sys.exit("skim: %s" % exc)
    except DocumentError as exc:
        sys.exit("skim: %s: %s" % (args.file, exc))
    except ValueError:
        newer = OLD.get(ext_of(args.file))
        print("%s | %d bytes | binary, not shown%s" % (args.file, size, ". This format cannot be read here. Save or export it as %s" % newer if newer else ""))
        return
    ext = ext_of(args.file)
    if args.lines:
        first, _, last = args.lines.partition("-")
        lines, start = text.split("\n"), max(1, int(first))
        for n, line in enumerate(lines[start - 1:int(last or first)], start):
            print("%d\t%s" % (n, line))
        return print_attached(lines, ext, set(range(start, int(last or first) + 1)))
    if args.show:
        return show(args.file, text, ext, args.show)
    summary, items = outline(text, ext, limit)
    print("%s | %d lines | %d bytes" % (args.file, text.count("\n") + 1 if text else 0, size))
    print(summary)
    if ext in DOCUMENTS:
        print("Line numbers refer to the text inside. Read it with --find, --show or --lines.")
        limit -= 1
    room = limit - 2
    headings = summary.startswith("headings:")
    shown, omitted = fit(items, room if len(items) <= room else room - 1, headings)
    for depth, where, body in shown:
        print("%s%s%s" % ("  " * depth, where + "  " if where else "", clip(body, 620)))
    if omitted:
        deeper = headings and {d for d, _, _ in shown}.isdisjoint(
            {it[0] for it in items if it not in shown})
        print("... %d entries omitted%s (raise --max to see more)" % (
            omitted, ", all of them sub-headings of the ones above" if deeper else ""))


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
