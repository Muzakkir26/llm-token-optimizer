#!/usr/bin/env python3
"""Turn a document into plain text that the other scripts can work on.

  Word (.docx), PowerPoint (.pptx), Excel (.xlsx, .xlsm), Jupyter (.ipynb): built in
  LibreOffice (.odt, .ods, .odp), e-mail (.eml), e-books (.epub), .rtf: built in
  PDF: needs `pip install pypdf`, or the pdftotext program

Headings, slides, sheets, pages and notebook cells become Markdown headings.
Pictures are left out. Charts are given as their numbers. Run directly, it prints the text.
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
from decimal import Decimal
from xml.etree import ElementTree

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out

SHEETS = {".xlsx", ".xlsm", ".ods"}
OFFICE = {".docx", ".docm", ".pptx", ".pptm"} | SHEETS
OTHER = {".odt": "read_odt", ".ods": "read_ods", ".odp": "read_odp", ".eml": "read_eml", ".epub": "read_epub", ".rtf": "read_rtf"}
DOCUMENTS = OFFICE | set(OTHER) | {".pdf", ".ipynb"}
OLD = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx", ".xlsb": ".xlsx", ".pages": ".docx", ".numbers": ".xlsx", ".key": ".pptx", ".msg": ".eml"}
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

    def web(self, name):
        """{relationship id: address} of the links in one part that lead outside the file."""
        folder, base = posixpath.split(name)
        root = self.xml("%s/_rels/%s.rels" % (folder, base))
        return {rel.get("Id"): rel.get("Target", "") for rel in (root if root is not None else [])
                if rel.get("TargetMode") == "External" and rel.get("Type", "").endswith("/hyperlink")}

    def drawn(self, node, links):
        """The text of a chart or SmartArt that a chart or relIds element points to."""
        kind = local(node)
        try:
            root = self.xml(links.get(attr(node, "id" if kind == "chart" else "dm"), ("", ""))[1])
        except DocumentError:
            root = None
        if root is None:
            return "[A %s that could not be read]" % ("chart" if kind == "chart" else "diagram")
        return chart_text(root) if kind == "chart" else "[Diagram: %s]" % " | ".join(
            t for t in (" ".join(run_text(p).split()) for p in root.iter() if local(p) == "p") if t)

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


def chart_text(root):
    """The title and every series of a chart, as label=value."""
    def stored(node, *names):
        """The values that Office keeps next to the reference to a sheet, by position."""
        part = next((c for c in node if local(c) in names), None)
        points = [p for p in part.iter() if local(p) == "pt"] if part is not None else []
        return {int(p.get("idx") or 0): " ".join("".join(v.text or "" for v in p if local(v) == "v").split()) for p in points}

    title = child(root, "chart", "title")
    title = " ".join(run_text(title).split()) if title is not None else ""
    series_of = [s for s in root.iter() if local(s) == "ser"]
    out = ["[Chart%s]" % (": " + title if title else "")]
    if not any(stored(s, "val", "yVal") for s in series_of):
        out.append("WARNING, the numbers of this chart could not be read")
    for series in series_of:
        labels, values = stored(series, "cat", "xVal"), stored(series, "val", "yVal")
        name = " ".join(stored(series, "tx").values()) or " ".join(
            v.text or "" for tx in series if local(tx) == "tx" for v in tx if local(v) == "v")
        shown = ["%s=%s" % (labels.get(n, n + 1), values[n]) for n in sorted(values)]
        out.append("%s: %s%s" % (name or "Series", ", ".join(shown[:200]), ", and %d more" % (len(shown) - 200) if len(shown) > 200 else ""))
    return "\n".join(out)


def cell_text(text):
    return " ".join(text.split()).replace("|", "\\|")


# ---------- Word ----------

SYMBOLS = {"FE": "\u2612", "FD": "\u2612", "FC": "\u2713", "FB": "\u2717", "A8": "\u2610", "6F": "\u2610", "A7": "-", "B7": "-", "D8": "-",
           "E0": "->", "E8": "->"}


def run_text(node):
    """Visible text under a node. Tracked deletions, the old place of moved text and fallback copies are skipped."""
    name = local(node)
    if name in ("del", "moveFrom", "Fallback", "delText", "instrText", "pPr", "rPr"):
        return ""
    if name == "t":
        return node.text or ""
    if name in ("chart", "relIds"):
        return node.get("told", "")
    if name in ("br", "cr"):
        return "\n"
    if name == "tab":
        return "\t"
    if name == "noBreakHyphen":
        return "-"
    if name == "sym":  # a character of a symbol font, often a tick box
        return SYMBOLS.get((attr(node, "char") or "").upper()[-2:], "[symbol]")
    if name == "docPr" and (node.get("descr") or "").strip():
        return "[Picture: %s]" % " ".join(node.get("descr").split())[:300]
    if name in ("sSup", "sSub", "f", "rad") and "/math" in node.tag:
        parts = {local(c): run_text(c) for c in node}
        wrap = lambda t: t if re.fullmatch(r"\w+", t) else "(%s)" % t  # noqa: E731
        return {"sSup": "{e}^{sup}", "sSub": "{e}_{sub}", "f": "{num}/{den}", "rad": "sqrt{deg}{e}"}[name].format(
            **{k: "" if k == "deg" and not parts.get(k) else "[%s]" % parts[k] if k == "deg" else wrap(parts.get(k, ""))
               for k in ("e", "sup", "sub", "num", "den", "deg")})
    if name in ("footnoteReference", "endnoteReference"):
        return "[%s %s]" % ("note" if name[0] == "f" else "endnote", attr(node, "id"))
    if name == "commentReference":
        return "[comment %s]" % attr(node, "id")
    text = "".join(run_text(c) for c in node)
    if name == "r" and text.strip():
        look = child(node, "rPr")
        if look is not None:
            if any(attr(c, "val") not in ("0", "false") for c in look if local(c) in ("strike", "dstrike")) \
                    or look.get("strike") in ("sngStrike", "dblStrike"):
                text = re.sub(r"\S(?:.*\S)?", lambda m: "~~%s~~" % m.group(), text, count=1, flags=re.S)
            high = child(look, "vertAlign")
            if re.fullmatch(r"[-+\u2212]?\d+", text) and (
                    high is not None and attr(high, "val") == "superscript" or int(look.get("baseline") or 0) > 0):
                text = "^" + text  # m2 with a raised 2, or 10 to the power of 6
    if name == "hyperlink" and node.get("told") and node.get("told") not in text:
        text += " <%s>" % node.get("told")
    return node.get("told", "") + text.replace("~~~~", "") + "\n" if name == "p" else text


ROMAN = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))


def counted(n, kind):
    """A list number the way Word writes it."""
    if kind in ("lowerLetter", "upperLetter") and 0 < n <= 780:
        text = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
    elif kind in ("lowerRoman", "upperRoman") and 0 < n < 4000:
        text, rest = "", n
        for value, letters in ROMAN:
            text += letters * (rest // value)
            rest %= value
    else:
        return "%02d" % n if kind == "decimalZero" else "" if kind == "none" else str(n)
    return text.upper() if kind.startswith("upper") else text


def number_paragraphs(pack, root, styles):
    """Word stores 2.1 or (b) as a rule, not as text. Work the numbers out and note them on the paragraphs."""
    numbering = pack.xml("word/numbering.xml")
    value = lambda node, *path: attr(child(node, *path), "val") if child(node, *path) is not None else None  # noqa: E731
    kinds, lists, by_style = {}, {}, {}

    def whole(text, other=0):
        return int(text) if re.fullmatch(r"-?\d{1,9}", text or "") else other

    def levels_of(node):
        return {whole(attr(lvl, "ilvl")): dict(start=whole(value(lvl, "start")), kind=value(lvl, "numFmt") or "decimal", text=value(lvl, "lvlText") or "",
                                               style=value(lvl, "pStyle"), keep=value(lvl, "lvlRestart") == "0", plain=child(lvl, "isLgl") is not None)
                for lvl in node if local(lvl) == "lvl"}

    for style in styles if styles is not None else []:
        if local(style) == "style":
            props = child(style, "pPr", "numPr")
            by_style[attr(style, "styleId")] = (value(props, "numId") if props is not None else None,
                                                value(props, "ilvl") if props is not None else None, value(style, "basedOn"))
    for node in numbering if numbering is not None else []:
        if local(node) == "abstractNum":
            kinds[attr(node, "abstractNumId")] = (levels_of(node), value(node, "numStyleLink"))
        elif local(node) == "num":
            changed = {whole(attr(o, "ilvl")): (value(o, "startOverride"), levels_of(o)) for o in node if local(o) == "lvlOverride"}
            lists[attr(node, "numId")] = (value(node, "abstractNumId"), changed)
    counts, begun = {}, set()

    def from_style(name):
        level = None
        for _ in range(20):
            if name not in by_style:
                break
            number, own, base = by_style[name]
            level = level if level is not None else own
            if number is not None:
                return number, level
            name = base
        return None, level

    hidden = {id(p) for f in root.iter() if local(f) == "Fallback" for p in f.iter()}
    for p in root.iter():
        props = child(p, "pPr") if local(p) == "p" and id(p) not in hidden else None
        if props is None or child(props, "rPr", "del") is not None or child(props, "rPr", "moveFrom") is not None:
            continue
        style, own = value(props, "pStyle"), child(props, "numPr")
        number, level = from_style(style)
        if own is not None:
            number, level = value(own, "numId") or number, value(own, "ilvl") or level
        if number in (None, "0"):
            continue
        kind, changed = lists.get(number, (None, {}))
        levels, link = kinds.get(kind, ({}, None))
        if not levels and link:  # defined by a list style
            kind = lists.get(from_style(link)[0], (None,))[0]
            levels = kinds.get(kind, ({}, None))[0]
        if level is None:
            level = next((n for n, rule in levels.items() if rule["style"] and rule["style"] == style), 0)
        level = whole(level)
        levels = dict(levels, **{n: own_levels[n] for n, (_, own_levels) in changed.items() if n in own_levels}) if changed else levels
        if level not in levels:
            p.set("told", "- ")
            continue
        now = counts.setdefault(kind, {})
        start = changed.get(level, (None,))[0]
        if start is not None and (number, level) not in begun:  # the list starts again, once
            begun.add((number, level))
            now[level] = whole(start) - 1
        now[level] = now.get(level, levels[level]["start"] - 1) + 1
        for n in [n for n in now if n > level and not levels.get(n, {}).get("keep")]:
            del now[n]
        rule = levels[level]
        if rule["kind"] == "bullet":
            p.set("told", "- ")
            continue

        def part(m):
            n = int(m.group(1)) - 1
            if n not in levels:
                return ""
            return counted(now.get(n, levels[n]["start"]), "decimal" if rule["plain"] else levels[n]["kind"])
        text = re.sub(r"%([1-9])", part, rule["text"]).strip()
        if text:
            p.set("told", text + " ")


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
    out, lost = [], []
    try:
        number_paragraphs(pack, root, styles)
    except DocumentError:
        lost.append("the numbers of numbered paragraphs")
    try:
        links, web = pack.links(main), pack.web(main)
    except DocumentError:  # running_text says so
        links, web = {}, {}
    for node in root.iter():
        if local(node) in ("chart", "relIds"):
            node.set("told", pack.drawn(node, links))
        elif local(node) == "hyperlink" and attr(node, "id") in web:
            node.set("told", web[attr(node, "id")])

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
                    out.append("%s %s\n" % ("#" * min(level, 6), " ".join(re.sub(r"^- ", "", text).split())))
                elif node.get("told"):
                    out.append(plain(text))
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
        try:
            extra = pack.xml("word/%s.xml" % part)
        except DocumentError:
            lost.append("the %s" % part)
            continue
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
    out += ["\nWARNING, could not be read: %s. The file is damaged there" % what for what in lost]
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

def slide_lines(root, footers=None):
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
                lines.extend(n.get("told") for n in shape.iter() if local(n) in ("chart", "relIds") and n.get("told"))
            elif name == "sp":
                mark = next((n for n in shape.iter() if local(n) == "ph"), None)
                kind = (mark.get("type") or "body") if mark is not None else ""
                body = child(shape, "txBody")
                if body is not None and kind in ("dt", "ftr", "hdr") and footers is not None:
                    text = " ".join(run_text(body).split())
                    if text:
                        footers.append(text)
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
    links, out, footers = pack.links(main), [], {}
    slides = child(root, "sldIdLst")
    for number, item in enumerate(slides if slides is not None else [], 1):
        rel = next((v for k, v in item.attrib.items() if k.endswith("}id")), None)
        name = links.get(rel, ("", ""))[1]
        try:
            slide, own = pack.xml(name), pack.links(name)
        except DocumentError:
            slide = None
        if slide is None:
            out.append("# Slide %d\n\nWARNING, this slide could not be read. The file is damaged there\n" % number)
            continue
        for node in slide.iter():
            if local(node) in ("chart", "relIds"):
                node.set("told", pack.drawn(node, own))
        below = []
        title, lines = slide_lines(slide, below)
        for text in dict.fromkeys(below):
            footers.setdefault(text, []).append(number)
        if not lines and any(local(n) == "pic" for n in slide.iter()):
            lines = ["(only pictures on this slide)" if not title else "(the rest of this slide is a picture)"]
        hidden = " (hidden)" if slide.get("show") == "0" else ""
        out += ["# Slide %d%s%s\n" % (number, ": " + title if title else "", hidden)] + lines
        for kind, target in own.values():
            if kind not in ("comments", "notesSlide"):
                continue
            try:
                part = pack.xml(target)
            except DocumentError:
                out.append("WARNING, the %s of this slide could not be read. The file is damaged there" % ("notes" if kind == "notesSlide" else "comments"))
                continue
            if kind == "comments":
                for note in part.iter() if part is not None else []:
                    text = " ".join((note.text or "").split()) if local(note) == "text" else \
                        " ".join(run_text(note).split()) if local(note) == "txBody" else ""
                    if text:
                        out.append("Comment: " + text)
            notes = part if kind == "notesSlide" else None
            if notes is not None:
                text = slide_lines(notes)[1]
                if text:
                    out += ["", "Notes: " + "\n".join(text)]
        out.append("")
    if footers:
        out += ["# Footers\n"] + ["- [slide %s] %s" % (ranges(on), text) for text, on in footers.items()]
    return "\n".join(out)


# ---------- Excel ----------

def ranges(numbers):
    """1, 2, 3, 7 as 1-3, 7"""
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join("%d" % a if a == b else "%d-%d" % (a, b) for a, b in out)


def letters(n):
    text = ""
    while n > 0:
        n, rest = divmod(n - 1, 26)
        text = chr(65 + rest) + text
    return text


HIDDEN = {}  # sheet name: the numbers of its hidden rows, for table.py


MERGED = {}  # sheet name: [(column, first row, last row)] of cells merged downwards, for table.py


def merged_note(name, ranges_of):
    """Excel stores a merged cell once, on its first row. Say which rows it stands for."""
    MERGED[name] = []
    for ref in ranges_of:
        m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref or "")
        if m and int(m.group(4)) > int(m.group(2)):
            MERGED[name].append((column(m.group(1)), int(m.group(2)), int(m.group(4))))
    down = ["%s%d-%d" % (letters(c + 1), a, b) for c, a, b in MERGED[name]]
    return ["- Merged downwards, written only on the first row: %s%s" % (", ".join(down[:30]), " and %d more" % (len(down) - 30) if len(down) > 30 else "")] if down else []


def sheet_notes(pack, name, page, rows, shares, money):
    """What belongs to a sheet but is not in its cells: hidden rows, comments, links and print headers.
    rows are the hidden ones, shares is {column number: a value} for the columns with percentages."""
    out = []
    if shares:
        first = next(iter(shares.values()))
        out.append("- Percentages in Excel, given here as fractions (%s is %s%%): column %s" % (
            first, "%.10g" % (float(first) * 100), ", ".join(letters(c) for c in sorted(shares)[:30])))
    if money:
        out.append("- Currency in Excel: %s" % "; ".join("%s in column %s" % (sign, ", ".join(letters(c) for c in sorted(cols)[:30])) for sign, cols in list(money.items())[:9]))
    if rows:
        shown = ranges(rows).split(", ")
        out.append("- Hidden rows, listed above like the others: %s%s" % (", ".join(shown[:30]), " and more, %d in all" % len(rows) if len(shown) > 30 else ""))
    widths = child(page, "cols")
    cols = [n for c in (widths if widths is not None else []) if c.get("hidden") in ("1", "true")
            for n in range(int(c.get("min") or 1), min(int(c.get("max") or 1), 16384) + 1)]
    cols = [c for c in cols if c <= 702]  # hiding everything to the right is only layout
    if cols:
        out.append("- Hidden columns, listed above like the others: %s" % re.sub(r"\d+", lambda m: letters(int(m.group())), ranges(cols)))
    try:
        links, web = pack.links(name), pack.web(name)
        newer = any(kind == "threadedComment" for kind, _ in links.values())
        drawn = []
        for kind, target in links.values():
            if kind == "drawing":
                for what, chart in pack.links(target).values():
                    if what == "chart":
                        title = child(pack.xml(chart), "chart", "title")
                        drawn.append("- Chart%s, drawn from cells" % (": " + " ".join(run_text(title).split()) if title is not None else ""))
            talk = pack.xml(target) if kind == ("threadedComment" if newer else "comments") else None
            for note in talk.iter() if talk is not None else []:
                if local(note) in ("comment", "threadedComment") and note.get("ref"):
                    text = " ".join("".join(c.text or "" for c in note.iter() if local(c) in ("t", "text")).split())
                    if text:
                        out.append("- Comment on %s: %s" % (note.get("ref"), text))
        out += drawn[:10] + (["- %d more charts" % (len(drawn) - 10)] if len(drawn) > 10 else [])
        cells = child(page, "hyperlinks")
        for link in cells if cells is not None else []:
            if web.get(attr(link, "id")):
                out.append("- Link in %s: %s" % (link.get("ref"), web[attr(link, "id")]))
    except DocumentError:
        out.append("- WARNING, the comments or links of this sheet could not be read. The file is damaged there")
    seen = child(page, "headerFooter")
    for part in seen if seen is not None else []:
        text = re.sub(r'&(?:"[^"]*"|\d+|K(?:[0-9A-Fa-f]{6}|\d\d[+-]\d{3})|[LCR](?=&?[LCR]|$)|[BIUESXYPNDTFAZGHO])', "", (part.text or "").replace("&&", "\0"))
        text = " | ".join(t.strip() for t in re.split(r"&[LCR]", text) if t.strip()).replace("\0", "&")
        if text:
            out.append("- Print %s: %s" % ("footer" if "Footer" in local(part) else "header", " ".join(text.split())))
    return list(dict.fromkeys(out))

def number_styles(pack):
    """{position of a cell style: how it shows a number}: "date", "hours", "percent", a number of digits, or a currency."""
    root, custom, found = pack.xml("xl/styles.xml"), {"9": "percent", "10": "percent", "46": "hours"}, {}
    custom.update((str(n), "date") for n in (*range(14, 23), 45, 47))
    if root is None:
        return found
    for fmt in child(root, "numFmts") if child(root, "numFmts") is not None else []:
        code = re.sub(r'"[^"]*"|\\.|\[(?!h|m|s)[^\]]*\]', "", fmt.get("formatCode", ""), flags=re.I)
        money = re.search(r"\[\$([^\]-]+)|([$\u20ac\u00a3\u00a5\u20b9])|\"\s*(EUR|USD|GBP|CHF|JPY|CNY|INR|SEK|NOK|DKK|PLN|CAD|AUD)\s*\"", fmt.get("formatCode", ""))
        custom[fmt.get("numFmtId")] = (
            "percent" if "%" in code else "hours" if re.match(r"\[(h+|m+|s+)\]", code, re.I) else
            "date" if re.search(r"[ymdhs]", code, re.I) and "general" not in code.lower() else
            len(code) if re.fullmatch(r"0{2,}", code) else (money.group(1) or money.group(2) or money.group(3)).strip() if money else None)
    for n, xf in enumerate(child(root, "cellXfs") if child(root, "cellXfs") is not None else []):
        if custom.get(xf.get("numFmtId", "0")):
            found[str(n)] = custom[xf.get("numFmtId", "0")]
    return found


def hours(value):
    """A length of time such as 36:30:00, which Excel stores as 1.52 days."""
    seconds = round(float(value) * 86400)
    return "%s%d:%02d:%02d" % ("-" if seconds < 0 else "", abs(seconds) // 3600, abs(seconds) // 60 % 60, abs(seconds) % 60)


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
    looks, out = number_styles(pack), []
    for sheet in child(root, "sheets"):
        rel = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
        kind, name = links.get(rel, ("", ""))
        out.append("# Sheet: %s%s" % (sheet.get("name"), " (hidden)" if (sheet.get("state") or "").lower().endswith("hidden") else ""))
        try:
            page = pack.xml(name) if kind != "chartsheet" else None
        except DocumentError:
            page = None
        if kind != "worksheet" or page is None:
            out.append("- %s\n" % ("Only a chart, no cells" if kind == "chartsheet" else "A dialog or macro sheet, not read" if page is not None else
                                   "WARNING, this sheet could not be read. The file is damaged there"))
            continue
        last, unseen, shares, money = 0, set(), {}, {}
        for row in child(page, "sheetData") if child(page, "sheetData") is not None else []:
            last = int(row.get("r") or last + 1)
            if row.get("hidden") in ("1", "true"):
                unseen.add(last)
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
                elif kind == "n" and value:
                    look = looks.get(cell.get("s"))
                    if look == "date":
                        value = as_date(value, base)
                    elif look == "hours":
                        value = hours(value)
                    elif isinstance(look, int) and value.isdigit():
                        value = value.zfill(look)  # a postcode such as 01234
                    elif len(value) > 15 and not value.isdigit():
                        value = "%.15g" % float(value)  # 721.1900000000001 is stored for 721.19
                        if re.search(r"e\+(1\d|2[0-4])$", value):
                            value = format(Decimal(value), "f")  # a long id or account number
                    if look == "percent":
                        shares.setdefault(at + 1, value)
                    elif isinstance(look, str) and look not in ("date", "hours"):
                        money.setdefault(look, set()).add(at + 1)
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
        HIDDEN[sheet.get("name")] = unseen
        merged = child(page, "mergeCells")
        out += merged_note(sheet.get("name"), [m.get("ref") for m in merged] if merged is not None else [])
        out += sheet_notes(pack, name, page, unseen, shares, money)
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

def filled_in(page):
    """What somebody typed into the form fields of a PDF page, and the notes stuck on it. They are not part of its text."""
    out = []
    try:
        for item in page.get("/Annots") or []:
            item = item.get_object()
            kind, up = item.get("/Subtype"), item.get("/Parent")
            up = up.get_object() if up is not None else {}
            if kind == "/Widget":
                value = item.get("/V", up.get("/V"))
                value = value.get_object() if hasattr(value, "get_object") else value
                value = ", ".join(map(str, value)) if isinstance(value, list) else str(value if value is not None else "")
                if item.get("/FT", up.get("/FT")) == "/Btn":
                    value = "not ticked" if value in ("/Off", "") else value.lstrip("/")
                name = ".".join(str(part.get("/T")) for part in (up, item) if part.get("/T"))
                if value.strip() and name and item.get("/FT", up.get("/FT")) != "/Sig":
                    out.append("[Form field] %s: %s" % (name, " ".join(value.split())))
            elif kind in ("/Text", "/FreeText", "/Highlight") and str(item.get("/Contents") or "").strip():
                out.append("[Note on this page] %s" % " ".join(str(item.get("/Contents")).split()))
    except Exception:  # pypdf raises many kinds
        out.append("WARNING, the form fields or notes of this page could not all be read")
    return list(dict.fromkeys(out))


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
            pages = ["\n".join([page.extract_text() or ""] + filled_in(page)) for page in reader.pages]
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
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in OTHER:
            import formats
            text = getattr(formats, OTHER[ext])(path)
        else:
            text = READERS[ext](path)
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
    if os.path.splitext(args.file)[1].lower() not in DOCUMENTS:
        ap.error("supported types: %s" % ", ".join(sorted(DOCUMENTS)))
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
