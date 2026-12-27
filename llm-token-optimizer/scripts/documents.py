#!/usr/bin/env python3
"""Turn a document into plain text that the other scripts can work on.

  Word (.docx), PowerPoint (.pptx), Excel (.xlsx, .xlsm), Jupyter (.ipynb): built in
  PDF: needs `pip install pypdf`, or the pdftotext program

Headings, slides, sheets, pages and notebook cells become Markdown headings.
Pictures, charts and page headers are left out. Run directly, it prints the text.
"""
import argparse
import datetime
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile
import zlib
from xml.etree import ElementTree

SHEETS = {".xlsx", ".xlsm"}
OFFICE = {".docx", ".docm", ".pptx", ".pptm"} | SHEETS
DOCUMENTS = OFFICE | {".pdf", ".ipynb"}
MAX_PART = 150_000_000  # refuse absurdly large parts, such as zip bombs


class DocumentError(ValueError):
    """The document cannot be read. The message says why."""


def local(node):
    return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""


def attr(node, name):
    """Attribute by local name, whatever its namespace."""
    return next((v for k, v in node.attrib.items() if k.rsplit("}", 1)[-1] == name), None)


def child(node, *names):
    for name in names:
        node = next((c for c in node if local(c) == name), None) if node is not None else None
    return node


class Package:
    """An Office file: a zip of XML parts."""

    def __init__(self, path):
        try:
            self.zip = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise DocumentError("not a readable Office file. It may be damaged, password protected "
                                "or in the older .doc/.xls/.ppt format")
        self.names = set(self.zip.namelist())

    def xml(self, name):
        if name not in self.names:
            return None
        if self.zip.getinfo(name).file_size > MAX_PART:
            raise DocumentError("%s inside the file is too large" % name)
        data = self.zip.read(name)
        if b"<!DOCTYPE" in data.replace(b"\0", b""):  # Office files never have one. UTF-16 has the zero bytes
            raise DocumentError("the file holds unexpected XML")
        try:
            return ElementTree.fromstring(data)
        except ElementTree.ParseError as exc:
            raise DocumentError("damaged file: %s" % exc)

    def links(self, name):
        """{relationship id: (kind, part name)} for one part."""
        folder, base = posixpath.split(name)
        root = self.xml("%s/_rels/%s.rels" % (folder, base))
        out = {}
        for rel in root if root is not None else []:
            if rel.get("TargetMode") != "External":
                target = rel.get("Target", "")
                full = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
                out[rel.get("Id")] = (rel.get("Type", "").rsplit("/", 1)[-1], full)
        return out


def plain(text):
    """Escape body text that would look like a heading or a code fence."""
    return re.sub(r"(?m)^(?=\s*(?:#{1,6}\s|`{3}|~{3}|=+\s*$|-{3,}\s*$))", r"\\", text)


def cell_text(text):
    return " ".join(text.split()).replace("|", "\\|")


# ---------- Word ----------

def run_text(node):
    """Visible text under a node. Tracked deletions and fallback copies are skipped."""
    name = local(node)
    if name in ("del", "Fallback", "delText", "instrText", "pPr", "rPr"):
        return ""
    if name == "t":
        return node.text or ""
    if name in ("br", "cr"):
        return "\n"
    if name == "tab":
        return "\t"
    if name == "noBreakHyphen":
        return "-"
    if name in ("footnoteReference", "endnoteReference"):
        return "[%s %s]" % ("note" if name[0] == "f" else "endnote", attr(node, "id"))
    return "".join(run_text(c) for c in node) + ("\n" if name == "p" else "")


def read_docx(path):
    pack = Package(path)
    main = "word/document.xml"
    root = pack.xml(main)
    if root is None:
        raise DocumentError("no Word document inside")
    levels = {}
    styles = pack.xml("word/styles.xml")
    for style in styles if styles is not None else []:
        name = child(style, "name")
        name = (attr(name, "val") or "").lower() if name is not None else ""
        m = re.match(r"heading (\d)", name)
        outline = child(style, "pPr", "outlineLvl")
        if m:
            levels[attr(style, "styleId")] = int(m.group(1))
        elif name == "title":
            levels[attr(style, "styleId")] = 1
        elif outline is not None and (attr(outline, "val") or "9") < "6":
            levels[attr(style, "styleId")] = int(attr(outline, "val")) + 1
    out = []

    def blocks(parent):
        for node in parent:
            name = local(node)
            if name == "p":
                text = run_text(node).strip("\n")
                if not text.strip():
                    continue
                props = child(node, "pPr")
                style = child(props, "pStyle") if props is not None else None
                own = child(props, "outlineLvl") if props is not None else None
                level = levels.get(attr(style, "val")) if style is not None else None
                if level is None and own is not None and (attr(own, "val") or "9") < "6":
                    level = int(attr(own, "val")) + 1
                if level:
                    out.append("%s %s\n" % ("#" * min(level, 6), " ".join(text.split())))
                elif props is not None and child(props, "numPr") is not None:
                    out.append("- " + plain(text))
                else:
                    out.append(plain(text) + "\n")
            elif name == "tbl":
                for row in (r for r in node if local(r) == "tr"):
                    out.append("| %s |" % " | ".join(cell_text(run_text(c)) for c in row if local(c) == "tc"))
                out.append("")
            elif name in ("sdt", "sdtContent", "ins", "customXml", "smartTag", "moveTo"):
                blocks(node)

    blocks(child(root, "body"))
    for part, title in (("footnotes", "Footnotes"), ("endnotes", "Endnotes"), ("comments", "Comments")):
        extra = pack.xml("word/%s.xml" % part)
        rows = []
        for note in extra if extra is not None else []:
            if attr(note, "type") in ("separator", "continuationSeparator", "continuationNotice"):
                continue
            who = attr(note, "author")
            text = " ".join(run_text(note).split())
            if text:
                rows.append("- [%s] %s%s" % (attr(note, "id"), who + ": " if who else "", text))
        if rows:
            out += ["# %s\n" % title] + rows
    rows = running_text(pack, main, root)
    if rows:
        out += ["# Headers and footers\n"] + rows
    return "\n".join(out)


def running_text(pack, main, root):
    """The headers and footers of a Word file, each different text once, with where it is used."""
    lost = []  # what could not be read, so that nobody takes the text for complete
    try:
        links = pack.links(main)
    except DocumentError:
        links = {}
        lost.append("the list that says which header belongs to which page is damaged")
    sections = [n for n in root.iter() if local(n) == "sectPr"]
    settings, found = None, {}
    try:
        settings = pack.xml("word/settings.xml")
    except DocumentError:
        pass

    def is_on(parent, name):
        node = child(parent, name) if parent is not None else None
        return node is not None and (attr(node, "val") or "1").lower() not in ("0", "false", "off")

    def add(part, label):
        try:
            tree = pack.xml(part)
        except DocumentError:
            tree = None
        if tree is None:
            lost.append(label[0].lower() + label[1:])
            return
        text = " ".join(run_text(tree).split()) if tree is not None else ""
        if text and label not in found.setdefault((label.split()[0], text), []):
            found[label.split()[0], text].append(label)

    used, unlinked = set(), []
    for number, section in enumerate(sections, 1):
        for ref in section:
            kind = {"headerReference": "Header", "footerReference": "Footer"}.get(local(ref))
            part = links.get(attr(ref, "id"), ("", ""))[1]
            if not kind:
                continue
            pages = attr(ref, "type") or "default"
            label = kind + {"first": " of the first page", "even": " of even pages"}.get(pages, "")
            if (pages == "first" and not is_on(section, "titlePg")) or (pages == "even" and not is_on(settings, "evenAndOddHeaders")):
                label += " (switched off in Word)"
            label += " in section %d" % number if len(sections) > 1 else ""
            if part:
                used.add(part)
                add(part, label)
            else:
                unlinked.append(label[0].lower() + label[1:])
    if not used:  # the links are missing or damaged
        for part in sorted(pack.names):
            m = re.fullmatch(r"word/(header|footer)\d*\.xml", part)
            if m:
                add(part, m.group(1).capitalize())
    if used or not found:
        lost += unlinked
    rows = ["- [%s] %s" % (", ".join(labels), text) for (_, text), labels in found.items()]
    return rows + ["- WARNING, could not be read: %s. The file is damaged there" % what for what in dict.fromkeys(lost)]


# ---------- PowerPoint ----------

def slide_lines(root):
    title, lines = "", []

    def visit(node):
        nonlocal title
        for shape in node:
            name = local(shape)
            if name == "grpSp":
                visit(shape)
            elif name == "graphicFrame":
                for row in (n for n in shape.iter() if local(n) == "tr"):
                    lines.append("| %s |" % " | ".join(cell_text(run_text(c)) for c in row if local(c) == "tc"))
            elif name == "sp":
                mark = next((n for n in shape.iter() if local(n) == "ph"), None)
                kind = (mark.get("type") or "body") if mark is not None else ""
                body = child(shape, "txBody")
                if body is None or kind in ("sldNum", "dt", "ftr", "hdr"):
                    continue
                text = [t for t in run_text(body).split("\n") if t.strip()]
                if kind in ("title", "ctrTitle") and text and not title:
                    title = " ".join(" ".join(text).split())
                else:
                    lines.extend(plain(t) for t in text)

    tree = child(root, "cSld", "spTree")
    visit(tree if tree is not None else [])
    return title, lines


def read_pptx(path):
    pack = Package(path)
    main = "ppt/presentation.xml"
    root = pack.xml(main)
    if root is None:
        raise DocumentError("no presentation inside")
    links, out = pack.links(main), []
    slides = child(root, "sldIdLst")
    for number, item in enumerate(slides if slides is not None else [], 1):
        rel = next((v for k, v in item.attrib.items() if k.endswith("}id")), None)
        name = links.get(rel, ("", ""))[1]
        slide = pack.xml(name)
        if slide is None:
            continue
        title, lines = slide_lines(slide)
        hidden = " (hidden)" if slide.get("show") == "0" else ""
        out += ["# Slide %d%s%s\n" % (number, ": " + title if title else "", hidden)] + lines
        for kind, target in pack.links(name).values():
            notes = pack.xml(target) if kind == "notesSlide" else None
            if notes is not None:
                text = slide_lines(notes)[1]
                if text:
                    out += ["", "Notes: " + "\n".join(text)]
        out.append("")
    return "\n".join(out)


# ---------- Excel ----------

def date_styles(pack):
    """Positions of the cell styles that show a number as a date or time."""
    root, custom, found = pack.xml("xl/styles.xml"), {}, set()
    if root is None:
        return found
    for fmt in child(root, "numFmts") if child(root, "numFmts") is not None else []:
        code = re.sub(r'"[^"]*"|\\.|\[(?!h|m|s)[^\]]*\]', "", fmt.get("formatCode", ""), flags=re.I)
        custom[fmt.get("numFmtId")] = bool(re.search(r"[ymdhs]", code, re.I)) and "general" not in code.lower()
    for n, xf in enumerate(child(root, "cellXfs") if child(root, "cellXfs") is not None else []):
        fmt = xf.get("numFmtId", "0")
        if custom.get(fmt, int(fmt) in range(14, 23) or int(fmt) in (45, 46, 47)):
            found.add(str(n))
    return found


def as_date(value, base):
    try:
        number = float(value)
        if number < 0:
            return value
        if number < 1:
            return str((datetime.datetime(2000, 1, 1) + datetime.timedelta(seconds=round(number * 86400))).time())
        # Excel counts a 29 February 1900 that never existed.
        if base.year == 1899 and number < 61:
            number += 1
        when = base + datetime.timedelta(days=int(number), seconds=round(number % 1 * 86400))
    except (ValueError, OverflowError):
        return value
    return str(when.date()) if number % 1 == 0 else when.isoformat(" ")


def column(ref):
    n = 0
    for ch in re.match(r"[A-Z]*", ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(path):
    pack = Package(path)
    main = "xl/workbook.xml"
    root = pack.xml(main)
    if root is None:
        raise DocumentError("no workbook inside")
    links = pack.links(main)
    strings = []
    for kind, name in links.values():
        table = pack.xml(name) if kind == "sharedStrings" else None
        for item in table if table is not None else []:
            strings.append("".join(run_text(c) for c in item if local(c) in ("t", "r")))
    props = child(root, "workbookPr")
    base = datetime.datetime(1904, 1, 1) if props is not None and props.get("date1904") in ("1", "true") \
        else datetime.datetime(1899, 12, 30)
    dates, out = date_styles(pack), []
    for sheet in child(root, "sheets"):
        rel = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
        kind, name = links.get(rel, ("", ""))
        page = pack.xml(name) if kind == "worksheet" else None
        if page is None:
            continue
        out.append("# Sheet: %s%s" % (sheet.get("name"), " (hidden)" if (sheet.get("state") or "").lower().endswith("hidden") else ""))
        last = 0
        for row in child(page, "sheetData") if child(page, "sheetData") is not None else []:
            last = int(row.get("r") or last + 1)
            cells, at, width = [], -1, 0
            for cell in row:
                at = column(cell.get("r")) if cell.get("r") else at + 1
                kind, value = cell.get("t", "n"), child(cell, "v")
                value = (value.text or "") if value is not None else ""
                if kind == "s" and value:
                    value = strings[int(value)] if int(value) < len(strings) else ""
                elif kind == "inlineStr":
                    value = run_text(cell)
                elif kind == "b":
                    value = "TRUE" if value == "1" else "FALSE"
                elif kind == "n" and value and cell.get("s") in dates:
                    value = as_date(value, base)
                elif kind == "n" and len(value) > 15:
                    value = "%.15g" % float(value)  # 721.1900000000001 is stored for 721.19
                if not value and child(cell, "f") is not None:
                    value = "=" + (child(cell, "f").text or "")  # never calculated
                if value and at - width > 20:  # a long gap: name the cell instead of writing commas
                    cells.append("%s=%s" % (cell.get("r"), value))
                    width = at + 1
                elif value:
                    cells += [""] * (at - width) + [value]
                    width = at + 1
            if cells:
                out.append("%d: %s" % (last, ",".join(
                    '"%s"' % c.replace('"', '""').replace("\n", " ") if re.search(r'[",\n]', c) else c for c in cells)))
        out.append("")
    return "\n".join(out)


# ---------- Jupyter ----------

def read_ipynb(path):
    with open(path, encoding="utf-8-sig") as fh:
        try:
            book = json.load(fh)
            cells = book["cells"]
        except (ValueError, KeyError, TypeError):
            raise DocumentError("not a readable notebook, or in the format used before 2014")
    join = lambda v: "".join(v) if isinstance(v, list) else str(v or "")  # noqa: E731
    meta = book.get("metadata")
    kernel = meta.get("kernelspec") if isinstance(meta, dict) else None
    lang = str(kernel.get("language") or "") if isinstance(kernel, dict) else ""
    out, depth = [], 0

    def fenced(text, kind=""):
        ticks = "`" * max([3] + [len(t) + 1 for t in re.findall(r"`{3,}", text)])
        out.extend([ticks + kind, text.rstrip("\n"), ticks])

    for n, cell in enumerate(cells, 1):
        source = join(cell.get("source"))
        if cell.get("cell_type") != "code":
            out += [source.rstrip("\n"), ""]
            for m in re.finditer(r"(?m)^(#{1,6})\s", re.sub(r"(?s)```.*?```", "", source)):
                depth = len(m.group(1))
            continue
        first = next((ln.strip() for ln in source.split("\n") if ln.strip() and not ln.lstrip().startswith("#")), "")
        out.append("%s Cell %d: %s" % ("#" * min(depth + 1, 6), n, first[:80]))
        fenced(source, lang)
        for item in cell.get("outputs") or []:
            data = item.get("data") or {}
            text = join(item.get("text") or data.get("text/plain"))
            if item.get("output_type") == "error":
                text = "%s: %s" % (item.get("ename"), item.get("evalue"))
            if any(k.startswith("image/") for k in data):
                out.append("[picture not shown]")
            elif text.strip():
                out.append("Output:")
                fenced(text)
        out.append("")
    return "\n".join(out)


# ---------- PDF ----------

def pdf_pages(path):
    """Return ([page text], {page number: bookmark title})."""
    try:
        import logging
        import pypdf
    except ImportError:
        pypdf = None
    if pypdf:
        logging.getLogger("pypdf").setLevel(logging.CRITICAL)
        try:
            reader = pypdf.PdfReader(path)
            if reader.is_encrypted and not reader.decrypt(""):
                raise DocumentError("the PDF needs a password")
            pages = [page.extract_text() or "" for page in reader.pages]
        except DocumentError:
            raise
        except Exception as exc:
            raise DocumentError("cannot read this PDF: %s" % exc)
        marks = {}

        def walk(items):
            for item in items:
                if isinstance(item, list):
                    walk(item)
                    continue
                number = reader.get_destination_page_number(item)
                if number is not None and number >= 0:
                    marks.setdefault(number + 1, []).append(" ".join(str(item.title).split()))

        try:
            walk(reader.outline)
        except Exception:  # bookmarks are a bonus, and often broken
            pass
        return pages, {k: "; ".join(v[:3]) for k, v in marks.items()}
    if shutil.which("pdftotext"):
        res = subprocess.run(["pdftotext", "-enc", "UTF-8", os.path.abspath(path), "-"], capture_output=True)
        if res.returncode:
            raise DocumentError("cannot read this PDF: %s" % res.stderr.decode("utf-8", "replace").strip()[:200])
        pages = res.stdout.decode("utf-8", "replace").split("\f")
        return pages[:-1] if len(pages) > 1 and not pages[-1].strip() else pages, {}
    raise DocumentError("PDF text needs a reader. Run: pip install pypdf")


def read_pdf(path):
    pages, marks = pdf_pages(path)
    out = []
    for n, text in enumerate(pages, 1):
        # With bookmarks, plain pages sit one level below the chapter they belong to.
        out.append("%s Page %d%s\n" % ("##" if marks and n not in marks else "#", n, ": " + marks[n] if n in marks else ""))
        text = text.replace("\x00", "").strip()
        out.append(plain(text) if text else "(no text on this page, it may be a scan or a picture)")
        out.append("")
    return "\n".join(out)


READERS = {".docx": read_docx, ".docm": read_docx, ".pptx": read_pptx, ".pptm": read_pptx,
           ".xlsx": read_xlsx, ".xlsm": read_xlsx, ".ipynb": read_ipynb, ".pdf": read_pdf}


# Joined letters, special spaces and invisible hyphens that would hide a word from a search.
LETTERS = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl", 0xFB05: "st", 0xFB06: "st",
           0xA0: " ", 0x2007: " ", 0x202F: " ", 0x2009: " ", 0xAD: None, 0x200B: None, 0xFEFF: None,
           0x2010: "-", 0x2011: "-"}


def extract(path):
    """Return the text of a document. Raise DocumentError if it cannot be read."""
    try:
        text = READERS[os.path.splitext(path)[1].lower()](path)
    except DocumentError:
        raise
    except (ArithmeticError, AttributeError, EOFError, LookupError, RuntimeError, TypeError, ValueError,
            zipfile.BadZipFile, zlib.error) as exc:
        raise DocumentError("damaged or unusual file (%s: %s)" % (type(exc).__name__, exc))
    text = re.sub(r"[ \t]+(?=\n)", "", text.translate(LETTERS).replace("\r\n", "\n").replace("\r", "\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n") + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="a .docx, .pptx, .xlsx, .ipynb or .pdf file")
    args = ap.parse_args()
    if os.path.splitext(args.file)[1].lower() not in READERS:
        ap.error("supported types: %s" % ", ".join(sorted(READERS)))
    try:
        print(extract(args.file), end="")
    except (DocumentError, OSError) as exc:
        sys.exit("documents: %s: %s" % (args.file, exc))


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
