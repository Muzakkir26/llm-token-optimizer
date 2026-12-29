#!/usr/bin/env python3
"""Estimate the tokens and input cost of a file, a folder, or stdin.

Uses tiktoken if it is installed and can load its encoding. Otherwise uses a
character heuristic. Word, Excel, PowerPoint, PDF and Jupyter files are counted
by the text inside them. Only `--model gpt` with tiktoken gives an exact count.
"""
import argparse
import math
import os
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
from documents import DOCUMENTS, SHEETS, extract  # noqa: E402

CODE_EXTS = {
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java", ".go",
    ".rs", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift",
    ".kt", ".kts", ".scala", ".dart", ".sh", ".bash", ".zsh", ".sql", ".css",
    ".scss", ".less", ".html", ".xml", ".vue", ".svelte", ".r", ".lua", ".pl",
}
DATA_EXTS = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".yaml", ".yml", ".toml", ".ini", ".log"} | SHEETS
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "dist", "build", "target"}

# USD per 1M input tokens, December 2026. Prices change: pass --price for a real budget.
# "claude" is priced like opus.
DEFAULT_PRICE = {"claude": 4.00, "opus": 4.00, "sonnet": 2.00, "haiku": 0.10, "fable": 8.00, "gpt": 2.50}
LONG_PROMPT = {"haiku": (100_000, 0.50)}  # over this many tokens, the whole prompt costs this much
# tiktoken is OpenAI's tokenizer and undercounts Claude by roughly 15-20%.
CLAUDE_FACTOR = 1.2

_encoder = None
_encoder_tried = False


def get_encoder():
    """Return a tiktoken encoder, or None if it is missing or cannot load."""
    global _encoder, _encoder_tried
    if not _encoder_tried:
        _encoder_tried = True
        try:
            import tiktoken
            _encoder = tiktoken.get_encoding("o200k_base")
        except Exception:  # not installed, or offline on first download
            _encoder = None
    return _encoder


def count_tokens(text, dense=False, model="claude"):
    """Return the token count. dense=True means code or data, not prose."""
    if not text:
        return 0
    enc = get_encoder()
    if enc is not None:
        n = len(enc.encode(text, disallowed_special=()))
        return n if model == "gpt" else math.ceil(n * CLAUDE_FACTOR)
    # Scripts such as Chinese, Japanese and Korean run near 1 token per character.
    wide = sum(1 for ch in text if ord(ch) >= 0x2E80)
    return math.ceil(wide + (len(text) - wide) / (3 if dense else 4))


def method_note(model="claude"):
    if get_encoder() is None:
        return ("ESTIMATE: heuristic, ~4 chars/token for prose, ~3 for code and data "
                "(tiktoken not available)")
    if model != "gpt":
        return "ESTIMATE: tiktoken x %.1f, because tiktoken undercounts Claude" % CLAUDE_FACTOR
    return "tiktoken o200k_base (exact for GPT-4o and later models that use it)"


def is_dense(path):
    return os.path.splitext(path)[1].lower() in CODE_EXTS | DATA_EXTS


def read_text(path):
    """Read a file or stdin ('-'), as text. Raise ValueError if it is binary."""
    if path != "-" and os.path.splitext(path)[1].lower() in DOCUMENTS:
        return extract(path)
    if path == "-":
        data = sys.stdin.buffer.read()
    else:
        with open(path, "rb") as fh:
            data = fh.read()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    if b"\x00" in data:
        raise ValueError("binary file")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def measure(path, model, dense=None):
    text = read_text(path)
    dense = is_dense(path) if dense is None else dense
    return {
        "chars": len(text),
        "words": len(text.split()),
        "lines": len(text.splitlines()),
        "tokens": count_tokens(text, dense, model),
    }


def walk(root):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in names:
            path = os.path.join(base, name)
            if not name.startswith(".") and os.path.isfile(path) and not os.path.islink(path):
                yield path


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="file, folder, or - for stdin")
    ap.add_argument("--model", choices=list(DEFAULT_PRICE), default="claude",
                    help="sets the price and how tokens are counted (default: claude)")
    ap.add_argument("--price", type=float, metavar="USD",
                    help="input price per 1M tokens (default: %s)" % ", ".join("%s %.2f" % p for p in DEFAULT_PRICE.items()))
    ap.add_argument("--code", action="store_true",
                    help="treat stdin as code (3 chars/token) in the heuristic")
    ap.add_argument("--top", type=int, default=30, metavar="N",
                    help="folder mode: list the N largest files, 0 = all (default: 30)")
    args = ap.parse_args()
    price = DEFAULT_PRICE[args.model] if args.price is None else args.price
    if price < 0 or args.top < 0:
        ap.error("--price and --top cannot be negative")

    def cost(tokens):
        return "$%.6f" % (tokens / 1e6 * price)

    if os.path.isdir(args.path):
        rows, skipped = [], 0
        for path in walk(args.path):
            try:
                rows.append((measure(path, args.model), os.path.relpath(path, args.path)))
            except (ValueError, OSError):
                skipped += 1
        rows.sort(key=lambda r: (-r[0]["tokens"], r[1]))
        fmt = "%10s %10s %9s %8s %12s  %s"
        print(fmt % ("tokens", "chars", "words", "lines", "cost", "file"))
        shown = rows[:args.top] if args.top else rows
        for m, name in shown:
            print(fmt % (m["tokens"], m["chars"], m["words"], m["lines"], cost(m["tokens"]), name))
        if len(shown) < len(rows):
            print("... %d smaller files not listed (--top 0 lists all)" % (len(rows) - len(shown)))
        total = {k: sum(m[k] for m, _ in rows) for k in ("tokens", "chars", "words", "lines")}
        print(fmt % (total["tokens"], total["chars"], total["words"], total["lines"],
                     cost(total["tokens"]), "TOTAL (%d files)" % len(rows)))
        tokens = total["tokens"]
        if skipped:
            print("skipped: %d binary or unreadable files" % skipped)
    else:
        try:
            m = measure(args.path, args.model, True if args.code else None)
        except (ValueError, OSError) as exc:
            sys.exit("count_tokens: %s: %s" % (args.path, exc))
        tokens = m["tokens"]
        print("characters: %d" % m["chars"])
        print("words:      %d" % m["words"])
        print("lines:      %d" % m["lines"])
        print("tokens:     %d" % m["tokens"])
        print("cost:       %s" % cost(m["tokens"]))
    print("price:      $%.2f per 1M tokens%s"
          % (price, "" if args.price is not None else " (default for %s, change it with --model or --price)" % args.model))
    most, higher = LONG_PROMPT.get(args.model, (tokens, 0))
    if args.price is None and tokens > most:
        print("CAREFUL:    a prompt over %s tokens costs $%.2f per 1M, so all of this in one prompt is $%.6f" % (
            format(most, ","), higher, tokens / 1e6 * higher))
    print("method:     %s" % method_note(args.model))


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
