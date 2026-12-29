"""Run with: python3 -m unittest discover tests"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "llm-token-optimizer")
SCRIPTS = os.path.join(SKILL, "scripts")
sys.path.insert(0, SCRIPTS)
sys.dont_write_bytecode = True
import compress as c  # noqa: E402
import count_tokens as ct  # noqa: E402
import logs  # noqa: E402
import skim as sk  # noqa: E402
import tidy  # noqa: E402


def run(script, *args, stdin=None, **kwargs):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args],
                          input=stdin, capture_output=True, encoding="utf-8", **kwargs)


def level2(text):
    return c.compress(text, 2)[0]


class Compress(unittest.TestCase):
    def test_saves_20_percent_and_keeps_facts(self):
        path = os.path.join(HERE, "samples", "wordy.txt")
        with open(path, encoding="utf-8") as fh:
            before = fh.read()
        # Leave out greeting, signature and disclaimer: the paragraph alone must save 20%.
        para = before.split("\n\n")[1]
        after = level2(para)
        self.assertLess(ct.count_tokens(after), 0.8 * ct.count_tokens(para))
        for fact in ["14 March 2025", "3 March", "6 hours", "1,240", "Marcus Webb", "`sync_invoices()`",
                     "daily", "2.5%", "roll back before 06:00 UTC", "$18,500", "not very flexible",
                     '"in order to proceed, we need written approval"', "missed its deadline",
                     "https://example.com/in-order-to/plan?id=77", "most of the"]:
            self.assertIn(fact, after)
        self.assertIn("Elena Ortiz", level2(before))

    def test_rule_count(self):
        self.assertGreaterEqual(len(c._table), 40)

    def test_meaning_is_kept(self):
        for same in ["It performs as well as Postgres.", "This is not a very good idea.",
                     "It isn't really done.", "Very few people came.", "The Very Large Telescope is here.",
                     "Users will have the ability to log in.", "As a matter of course, we log.",
                     "Call utilize(x) in src/very/really.py.", "At the end of the day, the till is counted.",
                     "Errors in the process of hiring.", "The derivative with respect to x is 3.5."]:
            self.assertEqual(level2(same), same)

    def test_grammar_after_edits(self):
        self.assertEqual(level2("It is an extremely large file."), "It is an extremely large file.")
        self.assertEqual(level2("A large number of the servers failed."), "Many of the servers failed.")
        self.assertEqual(level2("Please note that npm is slow."), "npm is slow.")
        self.assertEqual(level2("Please note that in order to log in, wait."), "To log in, wait.")

    def test_quoted_text_is_verbatim(self):
        for same in ['He said "in  order to win".', "> in order to  win", "```\nin order to\n\n\nx\n```"]:
            self.assertEqual(level2(same), same)

    def test_same_line_under_two_headings_stays(self):
        line = "- Requires approval from the finance team in every case.\n"
        self.assertEqual(level2("# A\n" + line + "# B\n" + line).count("finance"), 2)

    def test_postscript_is_not_a_signature(self):
        self.assertIn("5 May", level2("Hi.\n\nThanks,\nBob\nPS: deadline is 5 May"))

    def test_code_keeps_its_behaviour(self):
        for name in os.listdir(SCRIPTS):
            if name.endswith(".py"):
                with open(os.path.join(SCRIPTS, name), encoding="utf-8") as fh:
                    src = fh.read()
                out = c.compress(src, 2, ".py")[0]
                self.assertEqual(ast.dump(ast.parse(src)), ast.dump(ast.parse(out)))
                self.assertLess(len(out), len(src))
        js = 'const u = "http://a.b"; // drop\nconst r = /[/]\\/\\//g; /* drop */\nconst t = `// ${`/* keep */`}\n\n`;'
        out = c.compress(js, 1, ".js")[0]
        self.assertNotIn("drop", out)
        for keep in ['"http://a.b"', "/[/]\\/\\//g", "`// ${`/* keep */`}\n\n`"]:
            self.assertIn(keep, out)

    def test_data_is_lossless(self):
        doc = '{\n  "a  b": [1.50, 2],\n  "c": "x  y"\n}'
        self.assertEqual(c.compress(doc, 3, ".json")[0], '{"a  b":[1.50,2],"c":"x  y"}')
        rows = "a,b\n1,2\n1,2\n\n3,\"x\n\ny\"\n"
        self.assertEqual(c.compress(rows, 2, ".csv")[0], "a,b\n1,2\n1,2\n3,\"x\n\ny\"")

    def test_level3_respects_ratio(self):
        text = " ".join("Item %d covers topic %s in some detail today." % (i, chr(97 + i) * 5) for i in range(20))
        out = c.compress(text, 3, "", 0.3)[0]
        self.assertLessEqual(len(out), 0.33 * len(text))


    def test_facts_near_legal_words_stay(self):
        for fact in ("Verify the intended recipient before wiring $50,000 to account 99812.",
                     "All rights reserved under clause 4.2 expire on 1 June 2027.",
                     "Latency is extremely high and the checkout is very broken."):
            self.assertEqual(level2("Hello.\n\n" + fact), "Hello.\n" + fact)
        for gone in ("\u00a9 2024 Acme Ltd. All rights reserved.", "If you are not the intended recipient, delete this message.",
                     "This email is confidential and intended solely for the addressee."):
            self.assertEqual(level2("Meet at 5.\n\n" + gone), "Meet at 5.", gone)

    def test_recipient_and_dashes_in_ordinary_text_stay(self):
        for same in ("The courier found that Bob was not the intended recipient of the parcel.",
                     "If you are not the intended recipient of the grant, apply again next year.",
                     "The first part covers the plan.\n--\nThe second part covers the budget and it is a full sentence."):
            self.assertEqual(level2(same), same)
        self.assertEqual(level2("We meet Monday.\n\n--\nElena Ortiz\nVP Operations\ne@example.com"),
                         "We meet Monday.\nElena Ortiz\nVP Operations\ne@example.com")

    def test_text_with_null_characters_stays(self):
        for same in ("a \0404\0 b", "see `x` \0000\0 here", "I hope this helps. `\0000\0`"):
            self.assertEqual(level2(same), same)
        self.assertEqual(self.code(".css", "a { b: '\0404\0' }  /* x */"), "a { b: '\0404\0' }  /* x */")

    def test_contact_details_stay(self):
        out = level2("We meet Monday.\n\nThanks,\nElena Ortiz\nVP Operations\n+1 555-0199\nelena@example.com\n")
        self.assertEqual(out, "We meet Monday.\nElena Ortiz\nVP Operations\n+1 555-0199\nelena@example.com")

    def code(self, ext, text):
        return c.compress(text, 1, ext)[0]

    def test_directives_stay(self):
        for ext, keep, drop in (
                (".go", "//go:build linux\n//go:embed assets/*\npackage main", "// note\n"),
                (".ts", "// @ts-expect-error legacy\n// eslint-disable-next-line\nconst x = 1; /* istanbul ignore next */", "// note\n"),
                (".py", "#!/usr/bin/env python3\n# type: ignore[arg-type]\nx = 1  # noqa: E501", "# note\n"),
                (".sh", "#!/bin/sh\n# shellcheck disable=SC2086\necho $x", "# note\n")):
            first, rest = keep.split("\n", 1)
            self.assertEqual(self.code(ext, first + "\n" + drop + rest), keep)

    def test_ordinary_comments_are_not_directives(self):
        for note in ("Export the metrics", "Line 42 computes tax", "Flow control", "Ignored files", "Regional settings", "Coverage report",
                     "Ignore this long prose note", "eslint complains here", "Dart boards", "Type of thing", "Region names", "go: see below"):
            self.assertEqual(self.code(".py", "x = 1\n# %s\ny = 2  # %s" % (note, note)), "x = 1\ny = 2", note)
            self.assertEqual(self.code(".js", "a();\n// %s\nb(); /* %s */" % (note, note)), "a();\nb();", note)
            self.assertEqual(self.code(".sh", "a\n# %s\nb # %s" % (note, note)), "a\nb", note)
        for ext, line in ((".go", "//export Run"), (".go", "//line x.go:10"), (".js", "// @flow strict"), (".js", "//#region Setup"),
                          (".js", "/* @jsx h */"), (".js", "/* eslint no-console: 0 */"), (".js", 'import(/* webpackChunkName: "a" */ "b");'),
                          (".dart", "// ignore: avoid_print"), (".dart", "// ignore_for_file: x"), (".cs", "#region Setup"),
                          (".py", "x = 1  # why  # noqa: E501"), (".py", "x = 1  # pragma: no cover"), (".rb", "# rubocop:disable all"),
                          (".rs", "// SAFETY: checked above"), (".cpp", "// NOLINT(x)"), (".yml", "# yamllint disable-line")):
            self.assertEqual(self.code(ext, line), line)

    def test_shell_comment_after_a_quote(self):
        self.assertEqual(self.code(".sh", 'echo "ignore this"  # normal comment'), 'echo "ignore this"')
        for same in ("echo 'a # b'", 'echo "it\'s # here"', "echo it\\'s '# x'", 'echo "a" b#c', "x=${y# }", 'echo "$x"  # shellcheck disable=SC1'):
            self.assertEqual(self.code(".sh", same), same)

    def test_lines_inside_a_shell_string_stay(self):
        same = "code='\n#include <net/if.h>\nint a; # not a comment\n'\necho \"$code\""
        self.assertEqual(self.code(".sh", "# it's a note\n" + same + " # gone"), same)
        unclosed = "# note\necho 'a\n# b"
        self.assertEqual(self.code(".sh", unclosed), unclosed)

    def test_digit_separators(self):
        self.assertEqual(self.code(".cpp", "int a = 1'000; /* one\n two */ int b = 0xFF'AA; // three"), "int a = 1'000;\n int b = 0xFF'AA;")
        chars = "auto a = L'x', b = u8'/', c = '\"'; // gone"
        self.assertEqual(self.code(".cpp", chars), chars[:-8])

    def test_rust(self):
        src = "fn f<'a>(x: &'a str) -> &'a str { // one\n    /* two /* three\n */ four */\n    let q = '\"'; let e = '\\''; x // five\n}"
        self.assertEqual(self.code(".rs", src), "fn f<'a>(x: &'a str) -> &'a str {\n    let q = '\"'; let e = '\\''; x\n}")
        lines = 'let s = "one // not a comment\n\n  two /* nor this */"; // gone'
        self.assertEqual(self.code(".rs", lines), lines[:-8])

    def test_regex_or_division(self):
        self.assertEqual(self.code(".js", "if (ok(1)) /a/*b/.test(s);\nconst after = 1;"), "if (ok(1)) /a/*b/.test(s);\nconst after = 1;")
        self.assertEqual(self.code(".js", "x = (a + b) / 2; // note\ny = c / d;"), "x = (a + b) / 2;\ny = c / d;")
        unclosed = "a = 1; /* open\nconst after = 1;"
        self.assertEqual(self.code(".js", unclosed), unclosed)


class Log(unittest.TestCase):
    LOG = ("\x1b[32mstart\x1b[0m\n"
           + "".join("2025-03-01 10:00:%02d GET /item/%d 200\n" % (i, i) for i in range(30))
           + "2025-03-01 10:01:00 ERROR code 17 on host-4\n2025-03-01 10:01:01 ERROR code 18 on host-5\n"
           + "retry\n" * 5 + "".join("step %s\n" % (chr(97 + i) * 3) for i in range(26)) + "done in 4.2s\n")

    def test_every_error_survives_each_level(self):
        for level in (1, 2, 3):
            out = c.compress(self.LOG, level, ".log")[0]
            for keep in ("start", "ERROR code 17 on host-4", "ERROR code 18 on host-5", "done in 4.2s"):
                self.assertIn(keep, out)
            self.assertNotIn("\x1b", out)
            self.assertIn("retry  [x5]", out)

    def test_causes_and_traces_survive(self):
        steps = ["go %s" % w for w in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"]
        trace = (["Traceback (most recent call last):"]
                 + [t for n in range(8) for t in ('  File "m%d.py", line %d, in f' % (n, n), "    call_%d()" % n)] + ["StopIteration"])
        for part in (["read ENOENT"], ["GET /pay status=503"], ["worker exited with code 2"], trace,
                     ["cause: no column user_id"] + ["leaving %s" % w for w in "abcdef"] + ["make: *** Error 1"],
                     ["AssertionError"] + ["- expected value: %d" % n for n in range(6)]):
            for level in (2, 3):
                out = c.compress("\n".join(steps + part + steps), level, ".log")[0]
                for line in part:
                    self.assertIn(line, out)
                if level == 3:
                    self.assertNotIn("go z", out)

    def test_client_errors_and_causes_of_fatal_lines_survive(self):
        steps = ["go %s" % w for w in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"]
        for line in ("GET /api/0 status=429", '"GET /x HTTP/1.1" 403 12', "HTTP 401"):
            self.assertIn(line, c.compress("\n".join(steps + [line] + steps), 3, ".log")[0])
        many = [t for n in range(12) for t in ["error in part %s" % chr(97 + n)] + steps[:9]]
        cause = ["the disk is full", "closing a", "closing b", "closing c", "FATAL: stopping"]
        self.assertIn("the disk is full", c.compress("\n".join(many + steps + cause + steps), 3, ".log")[0])

    def test_marks_of_failed_tests_survive(self):
        steps = ["ok step %d done" % n for n in range(60)]
        for mark in ("\u2715 adds number %d", "    \u2717 case %d", " \u00d7 case %d", "not ok %d - case"):
            failed = [mark % n for n in range(1, 8)]
            for level in (2, 3):
                out = c.compress("\n".join(steps + failed + steps), level, ".log")[0]
                for line in failed:
                    self.assertIn(line, out)

    def test_similar_lines_are_counted(self):
        self.assertIn("/item/15 ", c.compress(self.LOG, 1, ".log")[0])
        out = c.compress(self.LOG, 2, ".log")[0]
        self.assertIn("/item/0 200\n[... 28 similar lines]\n2025-03-01 10:00:29 GET /item/29 200", out)

    def test_stdin(self):
        res = run("compress.py", "-", "--as", "log", stdin=self.LOG)
        self.assertEqual(res.returncode, 0)
        self.assertIn("lines hidden: 32", res.stderr)


class Skim(unittest.TestCase):
    def skim(self, name, body, *args):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            res = run("skim.py", path, *args)
            self.assertEqual(res.returncode, 0, res.stderr)
            return res.stdout

    def test_python(self):
        out = self.skim("a.py", "import os\nclass A(B):\n    async def f(self, x: int = 1) -> str:\n        pass\n")
        self.assertIn("L2-4  class A(B)", out)
        self.assertIn("L3-4  async def f(self, x: int=1) -> str", out)

    DECORATED = ("import functools\n\n@functools.lru_cache\ndef compute(x):\n    return x * 2\n\n"
                 "@app.route(\n    '/pay',\n)\n@login_required\ndef pay():\n    pass\n\n"
                 "@retry\nasync def fetch():\n    pass\n\n"
                 "@dataclass\n@final\nclass Order(Base):\n    @property\n    def total(self):\n        return 1\n\n"
                 "    def plain(self):\n        return 2\n")

    def test_no_warnings_about_the_file_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.py")
            with open(path, "w") as fh:
                fh.write("def f():\n    return '\\d'\n")
            self.assertEqual(run("skim.py", path).stderr, "")

    def test_decorated_function(self):
        self.assertIn("\nL3-5  def compute(x)\n", self.skim("a.py", self.DECORATED))

    def test_function_with_several_decorators(self):
        self.assertIn("\nL7-12  def pay()\n", self.skim("a.py", self.DECORATED))

    def test_decorated_async_function(self):
        self.assertIn("\nL14-16  async def fetch()\n", self.skim("a.py", self.DECORATED))

    def test_decorated_class(self):
        self.assertIn("\nL18-26  class Order(Base)\n", self.skim("a.py", self.DECORATED))

    def test_nested_decorated_function(self):
        self.assertIn("\n  L21-23  def total(self)\n", self.skim("a.py", self.DECORATED))
        inner = "def outer():\n    @wraps(f)\n    def inner():\n        pass\n    return inner\n"
        self.assertIn("\nL1-5  def outer()\n  L2-4  def inner()\n", self.skim("a.py", inner))

    def test_undecorated_function_starts_at_its_own_line(self):
        self.assertIn("\n  L25-26  def plain(self)\n", self.skim("a.py", self.DECORATED))
        self.assertEqual(self.skim("a.py", self.DECORATED, "--show", "plain").split("\n", 1)[1],
                         "25\t    def plain(self):\n26\t        return 2\n")

    def test_show_prints_decorators_with_their_line_numbers(self):
        for name, first, last in (("compute", 3, 5), ("pay", 7, 12), ("fetch", 14, 16), ("Order", 18, 26), ("total", 21, 23)):
            head, body = self.skim("a.py", self.DECORATED, "--show", name).split("\n", 1)
            self.assertTrue(head.endswith(":%d-%d" % (first, last)), head)
            lines = self.DECORATED.split("\n")
            self.assertEqual(body, "".join("%d\t%s\n" % (n, lines[n - 1]) for n in range(first, last + 1)))

    def test_show_does_not_repeat_a_decorated_method(self):
        same_name = "@one\nclass Run:\n    @two\n    def run(self):\n        pass\n"
        self.assertEqual(self.skim("a.py", same_name, "--show", "run").count("@two"), 1)

    def test_markers_above_definitions_in_other_languages(self):
        for name, text, wants in (
                ("a.ts", "@Component({\n  // don't )\n  template: `(`,\n})\n@Other\nexport class A {\n  @Input() size = 1;\n  go() {\n  }\n\n"
                         "  @Listen('a)')\n  hear() {\n  }\n  @Input() set big(v) {\n  }\n}\n",
                 ["L1-16  export class A", "L8-9  go()", "L11-13  hear()", "L14-15  set big(v)"]),
                ("A.java", "@Service\npublic class A {\n  @Inject private Bar bar;\n  void a() {\n  }\n\n  @Path(\n    \"/x\")\n  // why\n"
                           "  @Transactional\n  public void pay() {\n  }\n  @Override public void b() {\n  }\n}\n",
                 ["L1-15  public class A", "L4-5  void a()", "L7-12  public void pay()", "L13-14  public void b()"]),
                ("a.kt", "@file:JvmName(\"X\")\nclass B {\n}\n@Test fun a() {\n}\n", ["L2-3  class B", "L4-5  fun a()"]),
                ("a.rs", "#![no_std]\nmod m {\n}\n#[derive(Debug)]\n/// Doc\n#[serde(rename = \"]\")]\npub struct S<'a> {\n}\n#[test]\nfn a() {\n}\n"
                         "#[inline] fn b() {\n}\n",
                 ["L2-3  mod m", "L4-8  pub struct S<'a>", "L9-11  fn a()", "L12-13  fn b()"]),
                ("a.cs", "[assembly: X]\nclass A {\n  [HttpGet(\"a]\")]\n  [Authorize]\n  public int Go() {\n  }\n}\n",
                 ["L2-7  class A", "L3-6  public int Go()"]),
                ("a.php", "<?php\n#[Route('/a')]\nfunction go() {\n}\n# note\nfunction b() {\n}\n", ["L2-4  function go()", "L6-7  function b()"]),
                ("a.cpp", "[[nodiscard]]\nint go() {\n}\n", ["L1-3  int go()"]),
                ("a.js", "@broken(\nfunction a() {\n}\n", ["L2-3  function a()"])):
            out = self.skim(name, text)
            self.assertEqual([ln.strip() for ln in out.splitlines()[2:]], wants, name)

    def test_less_common_definitions(self):
        for name, text, want in (("A.java", "public @interface Role {\n  int value();\n}\n", ["L1-3  public @interface Role", "L2  int value();"]),
                                 ("a.kt", "operator fun get(n: Int): T = x\nannotation class B\n", ["L1  operator fun get(n: Int): T = x", "L2  annotation class B"]),
                                 ("a.rs", "extern \"C\" fn main() {\n}\n", ["L1-2  extern \"C\" fn main()"]),
                                 ("A.cs", "interface A {\n  void Go();\n}\n", ["L1-3  interface A", "L2  void Go();"]),
                                 ("a.h", "int go(int a,\n  const struct b *c);\n", None)):
            out = [ln.strip().rstrip(";") for ln in self.skim(name, text).splitlines()[2:]]
            if want:
                self.assertEqual(out, [w.rstrip(";") for w in want], name)
            else:
                self.assertEqual(len(out), 1, name)

    def test_show_prints_markers_in_other_languages(self):
        java = "class A {\n  @Transactional\n  void pay() {\n  }\n}\n"
        self.assertEqual(self.skim("A.java", java, "--show", "pay").split("\n", 1)[1], "2\t  @Transactional\n3\t  void pay() {\n4\t  }\n")

    def test_js(self):
        out = self.skim("a.js", "app.use = function use(fn) {\n  run(() => {\n  });\n};\n"
                                "class A {\n  go(a,\n     b) {\n    if (a) {\n    }\n  }\n}\n")
        self.assertIn("L1-4  app.use = function use(fn)", out)
        self.assertIn("L6-10  go(a, b)", out)
        self.assertNotIn("run(", out)
        self.assertNotIn("if (", out)

    def test_csv_quoted_newline(self):
        out = run("skim.py", os.path.join(HERE, "samples", "orders.csv")).stdout
        self.assertIn("columns: 5, rows: 5", out)

    def test_markdown_ignores_fences(self):
        out = self.skim("a.md", "# T\nintro\n```sh\n# not a heading\n```\n## S\nbody\n")
        self.assertIn("headings: 2", out)
        self.assertIn("L6-7  ## S | body", out)

    def test_json_bad_json_and_max(self):
        self.assertIn("keys: 1", self.skim("a.json", json.dumps({"k": [1, 2]})))
        self.assertIn("could not parse", self.skim("b.json", "{oops"))
        big = "".join("def f%d(): pass\n" % i for i in range(200))
        self.assertEqual(len(self.skim("c.py", big, "--max", "20").splitlines()), 20)

    def test_show(self):
        py = "class A:\n    def go(self):\n        return 1\n\n    def stop(self):\n        pass\n"
        out = self.skim("a.py", py, "--show", "go")
        self.assertIn("2\t    def go(self):\n3\t        return 1\n", out)
        self.assertNotIn("stop", out)
        self.assertEqual(self.skim("a.py", py, "--show", "A").count("def go"), 1)
        out = self.skim("a.md", "# T\n## One\na\n### Sub\nb\n## Two\nc\n", "--show", "one")
        self.assertIn("5\tb", out)
        self.assertNotIn("Two", out)
        self.assertNotEqual(run("skim.py", os.path.join(SKILL, "SKILL.md"), "--show", "nope").returncode, 0)

    def test_yaml_skips_block_scalars(self):
        out = self.skim("a.yml", "jobs:\n  run: |\n    fake: key\n  last: 1\n")
        self.assertIn("L1-4  jobs:", out)
        self.assertNotIn("fake", out)

    def test_folder_map(self):
        out = run("skim.py", SKILL).stdout
        self.assertIn("20 files", out)
        self.assertIn("count_tokens.py | ", out)
        self.assertIn("get_encoder", out)

    def test_empty_file(self):
        self.assertIn("empty", self.skim("a.md", ""))


class Outlines(unittest.TestCase):
    def outline(self, name, text, *args):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            res = run("skim.py", path, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def test_more_languages(self):
        for name, text, wanted in (
                ("a.sql", "-- create table no (\nCREATE TABLE users (\n  id int\n);\ncreate function f() returns int as $$\n select 1;\n$$ language sql;\n", ("L2-4  CREATE TABLE users", "L5-7  create function f()")),
                ("a.css", ".a,\n.b {\n  color: red;\n}\n@media (x) {\n  .c { d: e }\n}\n", ("L1-4  .a, .b", "L5-7  @media (x)", "  L6  .c { d: e }")),
                ("a.proto", "service S {\n  rpc Go(A) returns (A);\n}\n", ("L1-3  service S", "  L2  rpc Go(A)")),
                ("a.tf", "# resource no\nresource \"a\" \"b\" {\n  c = 1\n}\n", ("L2-4  resource",)),
                ("a.lua", "local function a(x)\n  return 1\nend\n", ("L1-3  local function a(x)",)),
                ("a.ex", "defmodule A do\n  def go(x) do\n    x\n  end\nend\n", ("L1-5  defmodule A do", "  L2-4  def go(x) do")),
                ("Makefile", "A = 1\nbuild: x\n\tgo\n\ntest:\n\tgo\n", ("L2-3  build: x", "L5-6  test:")),
                ("Dockerfile", "FROM a\nRUN x \\\n  y\nCMD z\n", ("L1  FROM a", "L2-3  RUN x", "L4  CMD z")),
                ("a.html", "<html><title>T</title>\n<h1>One</h1>\n<script>\nx\n</script>\n", ("L1  title: T", "L2  # One", "L3-5  <script>")),
                ("a.ts", "class C {\n  constructor(a: string) { b(); }\n  get v(): number { return 1; }\n  run = (x: number) => {\n    y(x);\n  };\n}\n",
                 ("  L2  constructor(a: string)", "  L3  get v(): number", "  L4-6  run = (x: number)"))):
            out = self.outline(name, text)
            for part in wanted:
                self.assertIn(part, out, name)
            self.assertNotIn(" no", out)


class Hook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("LLM_TOKEN_OPTIMIZER", "CLAUDE"))}
        self.env.update(HOME=self.home, USERPROFILE=self.home)
        self.big = os.path.join(self.home, "big.py")
        with open(self.big, "w") as fh:
            fh.write("".join("def f%d(x):\n    a = x + 1\n    b = a * 2\n    c = b - 3\n    print(a, b, c)\n"
                             "    d = [a, b, c, 'some more text to make this file long enough for an outline, line by line']\n"
                             "    return d\n\n" % i for i in range(150)))

    def send(self, event, **env):
        res = run("hook.py", stdin=event if isinstance(event, str) else json.dumps(event), env=dict(self.env, **env))
        self.assertEqual(res.returncode, 0)
        return json.loads(res.stdout)["hookSpecificOutput"] if res.stdout else None

    def read(self, session="s", **args):
        return {"hook_event_name": "PreToolUse", "tool_name": "Read", "session_id": session, "cwd": self.home,
                "tool_input": dict({"file_path": self.big}, **args)}

    def bash(self, command, stdout, **extra):
        return {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "tool_response": dict({"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}, **extra)}

    def test_first_read_gets_outline_second_goes_through(self):
        out = self.send(self.read())
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("L1-7 def f0(x)", out["permissionDecisionReason"])
        self.assertIsNone(self.send(self.read()))
        self.assertIsNotNone(self.send(self.read(session="other")))

    def test_blocked_and_outside_files_left_alone(self):
        self.assertIsNone(self.send(dict(self.read(), cwd=HERE)))
        os.mkdir(os.path.join(self.home, ".claude"))
        for rule, shown in (("Read(./big.py)", False), ("Read(**/*.py)", False), ("Read(~/**)", False), ("Read", False),
                            ("Read(./secret/**)", True), ("Bash(rm *)", True)):
            for kind in ("deny", "ask"):
                with open(os.path.join(self.home, ".claude", "settings.json"), "w") as fh:
                    json.dump({"permissions": {kind: [rule]}}, fh)
                out = self.send(self.read(session=rule + kind))
                self.assertEqual(out is not None, shown, (rule, kind))

    def test_document_rule_only_when_needed(self):
        event = {"hook_event_name": "SessionStart", "source": "startup", "cwd": self.home}
        self.assertNotIn("docx", self.send(event)["additionalContext"])
        os.mkdir(os.path.join(self.home, "files"))
        open(os.path.join(self.home, "files", "a.DOCX"), "w").close()
        self.assertIn("skim.py", self.send(event)["additionalContext"])

    def test_reads_left_alone(self):
        self.assertIsNone(self.send(self.read(offset=1, limit=50)))
        self.assertIsNone(self.send(self.read(file_path="/no/such/file.py")))
        self.assertIsNone(self.send(self.read(file_path=os.path.join(HERE, "samples", "wordy.txt"))))
        self.assertIsNone(self.send(self.read(), LLM_TOKEN_OPTIMIZER_OFF="1"))
        self.assertIsNone(self.send("not json"))

    LOG = "".join("compile unit %d in %d ms\n" % (i, i * 3) for i in range(900)) + "ERROR widget 7 missing\n"

    def test_long_log_is_shortened_and_saved(self):
        out = self.send(self.bash("cd app && make all", self.LOG))["updatedToolOutput"]
        self.assertIn("ERROR widget 7 missing", out["stdout"])
        self.assertLess(len(out["stdout"]), 600)
        self.assertEqual(set(out), {"stdout", "stderr", "interrupted", "isImage"})
        path = out["stdout"].split("Full output: ")[1].split("]")[0]
        with open(path) as fh:
            self.assertEqual(fh.read(), self.LOG)

    def test_failed_and_stopped_commands_are_left_alone(self):
        for extra in ({"interrupted": True}, {"exit_code": 2}):
            self.assertIsNone(self.send(self.bash("make", self.LOG, **extra)))

    def test_note_says_what_was_cut(self):
        words = "\n".join("compiled %s for %s" % (chr(97 + n % 26) * (n % 9 + 1), chr(97 + n % 23) * 9) for n in range(500))
        self.assertIn("Runs of similar lines were cut", self.send(self.bash("make", self.LOG))["updatedToolOutput"]["stdout"])
        self.assertIn("Other lines were cut, so search the full output",
                      self.send(self.bash("make", words))["updatedToolOutput"]["stdout"])

    def test_one_file_under_two_names(self):
        self.assertIsNotNone(self.send(self.read()))
        self.assertIsNone(self.send(self.read(file_path=os.path.join(self.home, ".", "big.py"))))

    def test_search_words_are_found(self):
        line = "a.min.js:3:" + "5 js include " + "x" * 4000 + "TARGET(" + "y" * 4000
        for command in ("rg --max-count 5 'TARGET\\(' a.min.js", 'rg -m5 -g "*.js" TARGET', "grep -rnA 3 --include '*.js' 'TARGET(' .",
                        "grep -e nothing -e TARGET f", "rg --regexp=TARGET", "git grep -n 'none\\|TARGET'", "grep -F 'TARGET(' f",
                        "grep -nE 'none|TARGET' f", "cd x && rg -- TARGET"):
            self.assertIn("TARGET(", self.send(self.bash(command, line))["updatedToolOutput"]["stdout"], command)
        self.assertIsNone(self.send(self.bash("rg absent", line)), "a line whose match is not found stays whole")

    def cut(self, command, line):
        """The shortened line, the note above it, and a check that the note leads to the whole output."""
        out = self.send(self.bash(command, line))
        if out is None:
            return None, None
        note, _, text = out["updatedToolOutput"]["stdout"].partition("\n")
        with open(re.search(r"Full output: (.+)\]$", note).group(1), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), line)
        return text, note

    def test_every_match_on_a_long_line_is_shown(self):
        gap = "x" * 4000
        for command, words, start in (
                ("rg 'FIRST|SECOND' bundle.min.js", ("FIRST", "SECOND"), "bundle.min.js:1:"),
                ("rg -e FIRST -e SECOND -e THIRD b.js", ("FIRST", "SECOND", "THIRD"), "b.js:1:"),
                ("grep -n 'FIRST\\|SECOND' b.js", ("FIRST", "SECOND"), "1:"),
                ("rg -in first", ("FIRST", "First", "first"), "b.js:1:"),
                ("grep -Fn 'a.b(' b.js", ("a.b(1", "a.b(2"), "b.js:1:"),
                ("rg WORD", ("WORD1", "WORD2", "WORD3"), "my folder/b.js:1:"),
                ("rg WORD", ("WORD1", "WORD2"), "C:\\my work\\b.js:1:"),
                ("rg FIRST a.js | grep SECOND", ("FIRST", "SECOND"), "a.js:1:"),
                ("grep '\\<WORD' b.js", ("WORD1", "WORD2"), "b.js:1:")):
            for line in (start + gap + " " + (gap + " ").join(words) + gap, start + (gap + " ").join(words)):
                text, note = self.cut(command, line)
                self.assertTrue(text.startswith(start), text[:80])
                self.assertTrue(all(w in text for w in words), command)
                self.assertIn("%d matches in this line]" % len(words), text)
                self.assertIn("every match is shown", note)
                self.assertLess(len(text), 2500)

    def test_matches_close_together_share_one_window(self):
        text, _ = self.cut("rg WORD", "b.js:1:" + "x" * 4000 + "WORD1" + "-" * 100 + "WORD2" + "y" * 4000)
        self.assertEqual((text.count("WORD1"), text.count("WORD2"), text.count("...")), (1, 1, 2))

    def test_matches_that_do_not_fit_are_counted(self):
        text, note = self.cut("rg WORD", "b.js:1:" + ("WORD" + "x" * 1000) * 40)
        shown = text.count("WORD")
        self.assertGreater(shown, 3)
        self.assertIn("40 matches in this line, %d NOT shown" % (40 - shown), text)
        self.assertIn("%d matches are NOT shown" % (40 - shown), note)

    def test_patterns_that_are_not_certain_leave_the_line_whole(self):
        line = "b.js:1:START" + "x" * 4000 + " aXa WORD " + "y" * 4000 + " bYb foo.bar " + "z" * 4000
        for command in ("grep -nE '^START|WORD' b.js", 'grep -E "aXa|$X" b.js', "grep -E 'aXa|$X' b.js", 'grep -F -e aXa -e "$X" b.js',
                        "grep -E \"aXa|`cat w`\" b.js", "grep -e '\\(a\\)X\\1' -e '\\(b\\)Y\\1' b.js", "rg 'WORD|[[:upper:]]Y' b.js",
                        "grep -E 'WORD|\\d' b.js", "grep 'WORD\\|[\\d]' b.js", "rg 'WORD|[a-z&&[b]]Y' b.js", "rg '(?x) W ORD' b.js", "rg 'WORD|' b.js",
                        "rg '' b.js", "rg 'WORD(' b.js", "rg -r new WORD b.js", "rg --replace=new WORD b.js", "rg -U WORD b.js",
                        "rg 'WO++RD' b.js", "grep -E 'WORD|WORD.*bYb' b.js", "rg WORD b.js | grep 'WORD.*bYb'", "ag -Q 'foo.bar' b.js", "cat b.js; grep WORD c.js", "rg -l WORD | xargs cat", "grep 'WORD\nbYb' b.js"):
            self.assertIsNone(self.send(self.bash(command, line)), command)

    def test_patterns_that_are_certain_are_still_shortened(self):
        line = "b.js:1:" + "x" * 4000 + " aXa WORD $scope a|b " + "y" * 4000 + " bYb foo.bar" + "z" * 4000 + " word end"
        for command, words in (("rg 'WORD|foo\\.bar' b.js", ("WORD", "foo.bar")), ("rg '[A-Z]{4}|b[XY]b' b.js", ("WORD", "bYb")),
                               ("rg '\\bword\\b' -i b.js", ("WORD", "word end")), ("grep -P 'WORD(?= )|(?<=foo)\\.bar' b.js", ("WORD", "foo.bar")),
                               ("grep -P '(?<!z)WORD' b.js", ("WORD",)), ("rg '(?:aXa|bYb)' b.js", ("aXa", "bYb")), ("rg 'WORD|end$' b.js", ("WORD", "end")),
                               ("grep -F '$scope' b.js", ("$scope",)), ("grep 'a|b' b.js", ("a|b",)), ("rg '[^x]Xa' b.js", ("aXa",)),
                               ("grep -n WORD $FILE", ("WORD",)), ("rg -S word b.js", ("WORD", "word end")), ("ag word b.js", ("WORD", "word end"))):
            text, note = self.cut(command, line)
            self.assertIsNotNone(text, command)
            self.assertTrue(all(w in text for w in words), command)
            self.assertIn("every match is shown", note)

    def test_slow_patterns_stop_early(self):
        code = "function(a,b){return a.b_c+d};" * 5000
        cases = (("rg -C1 '.*handler.*' dist", "a.js-1-" + code + "\na.js:2:handler()"), ("rg '(a+)+b' r.js", "r.js:1:" + "a" * 4000 + "!"),
                 ("rg '(\\w+\\s?)*;;' r.js", "r.js:1:" + "abc " * 2000))
        for command, out in cases:
            start = time.time()
            res = run("hook.py", stdin=json.dumps(self.bash(command, out)), env=self.env)
            self.assertLess(time.time() - start, 6, command)
            self.assertEqual((res.stdout, res.stderr, res.returncode), ("", "", 0), "the original stays, and no hook error is shown")

    def test_a_stopped_pattern_leaves_the_hook_working(self):
        slow = self.bash("rg '(a+)+b' r.js", "r.js:1:" + "a" * 4000 + "!")
        self.assertIsNone(self.send(slow))
        self.assertIsNotNone(self.cut("rg 'WO+RD' b.js", "b.js:1:" + "x" * 4000 + " WORD \u65e5\u672c " + "y" * 4000)[0])

    def test_many_long_lines_are_fast(self):
        out = "\n".join("b.js:%d:%sWORD%s" % (i, "x y " * 2000, "z w " * 2000) for i in range(60))
        start = time.time()
        text, _ = self.cut("rg WORD", out)
        self.assertLess(time.time() - start, 4)
        self.assertEqual(text.count("WORD"), 60)

    def test_unclear_searches_leave_long_lines_whole(self):
        line = "b.js:1:" + "x" * 4000 + " WORD " + "y" * 4000
        for command in ("rg '(?P<x' b.js", "rg 'WORD.*' b.js", "grep -f words.txt b.js", "grep '[[:upper:]]' b.js", "rg -v absent b.js",
                        "rg 'unclosed b.js", "rg 'z*' b.js", "rg WORD b.js; grep -f words.txt c.js"):
            self.assertIsNone(self.send(self.bash(command, line)), command)

    def test_only_the_first_search_of_a_command_counts(self):
        line = "a.min.js:1:SECOND" + "x" * 4000 + "FIRST" + "y" * 4000
        for command in ("rg FIRST a.min.js | grep -e SECOND", "rg FIRST a.min.js && grep -e SECOND b.js", "rg FIRST a.js; grep -e SECOND b",
                        "rg FIRST a.js || grep -e SECOND b", "rg FIRST a.js\ngrep -e SECOND b", "(cd x && rg FIRST) | head",
                        "rg 'none|FIRST' a.js 2>&1 | grep -e SECOND", 'rg "none|FIRST" a.js | head -5'):
            self.assertIn("FIRST", self.send(self.bash(command, line))["updatedToolOutput"]["stdout"], command)

    def test_file_names_with_spaces_stay_on_cut_lines(self):
        for start in ("my folder/dist/app.min.js:1:", "my folder/app.min.js:", "plain.js:7:", "7:"):
            out = self.send(self.bash("rg TARGET", start + "x" * 4000 + "TARGET" + "y" * 4000))["updatedToolOutput"]["stdout"]
            self.assertTrue(out.split("\n")[1].startswith(start + "... x"), out[:200])

    def test_reinstall_keeps_the_backup_when_the_old_path_has_a_space(self):
        path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(path))
        old = {"type": "command", "command": '"python3" "/x/llm-token-optimizer/my scripts/hook.py"'}
        with open(path, "w") as fh:
            json.dump({"hooks": {"PreToolUse": [{"matcher": "Read", "hooks": [old]}]}}, fh)
        with open(path + ".llm-token-optimizer.bak", "w") as fh:
            fh.write('{"model": "original"}')
        self.assertEqual(run("hook.py", "--install", env=self.env).returncode, 0)
        with open(path + ".llm-token-optimizer.bak") as fh:
            self.assertEqual(fh.read(), '{"model": "original"}')

    def test_grouping_never_changes_a_file_name(self):
        """Every grouped result must say the same file as before."""
        shapes = ("content/website/blog/posts/2024-%02d-05-about-x.md", "content/website/blog/posts/2024/%02d/05-about-x.md",
                  "content/website/blog/posts/10:%02d:05-notes.md", "content/website/blog/my posts/2024-%02d-05 a b.md",
                  "C:\\work\\website\\content\\posts\\2024-%02d-05-about-x.md", "db/migrations/versions/2023-%02d-11-1-add.sql",
                  "content/website/blog/posts/a:%02d.b.md", "content/website/blog/posts/plain%02d.md")
        for shape in shapes:
            for numbered in (True, False):
                for context in (False, True):
                    names, lines = [], []
                    for i in range(1, 13):
                        name = shape % i
                        for n in (1, 2, 9):
                            mark = "-" if context and n == 2 else ":"
                            names.append(name)
                            lines.append(name + (mark + str(n) if numbered else "") + mark + "TODO fix this 3-4-5 link")
                    out = self.send(self.bash("grep -rn TODO .", "\n".join(lines)))
                    if out is None:
                        continue
                    header, seen = "", []
                    for line in out["updatedToolOutput"]["stdout"].split("\n")[1:]:
                        if line.startswith("  "):  # a folder ends in a slash, a file in a colon
                            seen.append(header + line[2:])
                        elif line.endswith(("/", "\\", ".md:", ".sql:")):
                            header = line
                        else:
                            seen.append(line)
                    self.assertEqual(len(seen), len(lines), shape)
                    for was, now, name in zip(lines, seen, names):
                        self.assertTrue(now.startswith(name), (was, now))
                        self.assertEqual(now[len(name) + 1:], was[len(name) + 1:])
        dated = "\n".join("content/website/blog/posts/2024-%02d-05-about-x.md:%d:TODO" % (i, n) for i in range(1, 13) for n in range(1, 6))
        out = self.send(self.bash("grep -rn TODO .", dated))["updatedToolOutput"]["stdout"]
        self.assertIn("\ncontent/website/blog/posts/2024-10-05-about-x.md:\n  1:TODO", out, "still grouped")

    def test_a_name_with_a_colon_is_found_on_disk(self):
        if os.name == "nt":
            self.skipTest("Windows has no colons in file names")
        os.makedirs(os.path.join(self.home, "content/website/notes"))
        name = "content/website/notes/a: b"
        open(os.path.join(self.home, name), "w").close()
        out = self.send(self.bash("grep -r TODO content", "\n".join("%s:TODO %d and some more words" % (name, i) for i in range(40))))
        self.assertNotIn("notes/a:\n", str(out))

    DEEP = "services/billing/src/main/java/com/northwind/billing/internal/client/"

    def test_search_results_are_grouped_without_loss(self):
        lines = ["%sInvoice.java:%d:    call(%d);" % (self.DEEP, n, n) for n in range(1, 20)]
        lines += ["--", self.DEEP + "Invoice.java-40-  // near", self.DEEP + "Invoice.java:41:\tcall(41);"]
        lines += ["%sOther%d.java:7:call();" % (self.DEEP, n) for n in range(9)] + ["src/a.js:1:x"]
        text = "\n".join(lines)
        out = self.send(self.bash("grep -rn call .", text))["updatedToolOutput"]["stdout"].split("\n")
        self.assertIn("grouped", out[0])
        self.assertEqual(out[1:4], [self.DEEP + "Invoice.java:", "  1:    call(1);", "  2:    call(2);"])
        self.assertEqual(out[20:25], ["  19:    call(19);", "--", "  40-  // near", "  41:\tcall(41);", self.DEEP])
        self.assertEqual(out[25], "  Other0.java:7:call();")
        self.assertEqual(out[-1], "src/a.js:1:x")
        self.assertIsNone(self.send(self.bash("python3 report.py", text)), "only searches and lists are grouped")
        self.assertIsNone(self.send(self.bash("grep -rn call .; cat b", text + "\n  indented")), "would look grouped")
        self.assertIsNone(self.send(self.bash("grep -rn call .", "\n".join(lines[:5]))), "too short to matter")

    def test_file_lists_are_grouped(self):
        names = [self.DEEP + "File%d.java" % n for n in range(30)]
        want = [self.DEEP] + ["  File%d.java" % n for n in range(30)]
        for command in ("find . -name '*.java'", "git ls-files", "rg -l call", "rg --files", "grep -rl call ."):
            out = self.send(self.bash(command, "\n".join(names)))["updatedToolOutput"]["stdout"]
            self.assertEqual(out.split("\n")[1:], want, command)

    def test_built_in_search_tools(self):
        def tool(name, response):
            return self.send({"hook_event_name": "PostToolUse", "tool_name": name, "tool_input": {}, "tool_response": response})
        names = [self.DEEP + "File%d.java" % n for n in range(30)]
        out = tool("Glob", {"filenames": names, "numFiles": 30})["updatedToolOutput"]
        self.assertEqual((out["filenames"][1:3], out["numFiles"]), ([self.DEEP, "  File0.java"], 30))
        self.assertEqual(tool("Grep", {"mode": "files_with_matches", "filenames": names})["updatedToolOutput"]["filenames"][1], self.DEEP)
        out = tool("Grep", {"mode": "content", "filenames": [], "content": "\n".join(n + ":3:x" for n in names)})["updatedToolOutput"]
        self.assertEqual(out["content"].split("\n")[1:3], [self.DEEP, "  File0.java:3:x"])
        windows = "\n".join("C:\\work\\project\\source\\folder\\file.ts:%d:x" % n for n in range(60))
        out = tool("Grep", {"mode": "content", "filenames": [], "content": windows})["updatedToolOutput"]
        self.assertEqual(out["content"].split("\n")[1:3], ["C:\\work\\project\\source\\folder\\file.ts:", "  0:x"])
        for same in ({"filenames": names[:3]}, {"filenames": []}, {"mode": "count", "content": ""}, "text", None):
            self.assertIsNone(tool("Grep", same))

    def test_session_rules(self):
        def start(source):
            return self.send({"hook_event_name": "SessionStart", "source": source, "cwd": self.home})["additionalContext"]
        rules = start("startup")
        self.assertEqual((start("clear"), start("compact")), (rules, rules))
        self.assertLessEqual(ct.count_tokens(rules), 150)
        self.assertIn("Keep every test, check, warning and caveat", rules)
        self.assertNotIn("skim.py", rules, "no document help without documents")
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as fh:
            skill = fh.read()
        for line in rules.split("\n")[1:]:
            self.assertNotIn(line.lstrip("- "), skill, "the skill file does not repeat the session rules")
        open(os.path.join(self.home, "a.docx"), "w").close()
        self.assertIn("skim.py", start("compact"))
        self.assertNotIn("table.py", start("startup"))
        open(os.path.join(self.home, "b.xlsx"), "w").close()
        self.assertIn("table.py", start("startup"))

    def test_outline_work_is_skipped_when_it_cannot_help(self):
        code = ("import sys, json; sys.path.insert(0, %r); import count_tokens, skim, hook_files as hook\n"
                "def no(*a): raise SystemExit('worked for nothing')\n"
                % SCRIPTS)
        small = os.path.join(self.home, "small.py")
        with open(small, "w") as fh:
            fh.write("x = 1\n" * 800)
        check = code + "skim.load = no\nassert hook.outline_for({}, %r, '') is None" % small
        self.assertEqual(subprocess.run([sys.executable, "-c", check], env=self.env, capture_output=True, text=True).stderr, "")
        again = code + "assert hook.outline_for({}, %r, '')\nassert count_tokens.get_encoder() is None\nskim.outline = no\nassert hook.outline_for({}, %r, '') is None" % (self.big, self.big)
        self.assertEqual(subprocess.run([sys.executable, "-c", again], env=self.env, capture_output=True, text=True).stderr, "")

    def test_readme_names_the_current_version(self):
        root = os.path.dirname(HERE)
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            version = json.load(fh)["version"]
        with open(os.path.join(root, "README.md"), encoding="utf-8") as fh:
            self.assertEqual(re.findall(r"Current version: \*\*([\d.]+)\*\*", fh.read()), [version])

    def test_medium_files_are_shown_in_full(self):
        with open(self.big) as fh:
            text = fh.read()
        with open(self.big, "w") as fh:
            fh.write(text[:len(text) // 2])  # over 200 lines, under 6,000 tokens
        self.assertIsNone(self.send(self.read()))
        self.assertIsNone(self.send(dict(self.bash("cat big.py", text[:len(text) // 2]), cwd=self.home)))
        self.assertIsNotNone(self.send(self.read(), LLM_TOKEN_OPTIMIZER_TOKENS="1500"))

    def test_empty_name_in_cat(self):
        with open(self.big) as fh:
            event = dict(self.bash('cat "" big.py', fh.read()), cwd=self.home)
        self.assertIsNotNone(self.send(event))

    def test_settings_with_a_byte_order_mark(self):
        path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8-sig") as fh:
            fh.write('{"model": "x"}')
        self.assertEqual(run("hook.py", "--install", env=self.env).returncode, 0)
        with open(path) as fh:
            data = json.load(fh)
        data["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = 99
        with open(path, "w") as fh:
            json.dump(data, fh)
        run("hook.py", "--install", env=self.env)
        with open(path + ".llm-token-optimizer.bak", encoding="utf-8-sig") as fh:
            self.assertEqual(json.load(fh), {"model": "x"})  # still the file from before the first install

    def test_truncated_output_uses_the_saved_file(self):
        path = os.path.join(self.home, "full.txt")
        with open(path, "w") as fh:
            fh.write(self.LOG)
        out = self.send(self.bash("make", self.LOG[:9000], persistedOutputPath=path, persistedOutputSize=1))
        self.assertIn("ERROR widget 7 missing", out["updatedToolOutput"]["stdout"])
        self.assertIn(path, out["updatedToolOutput"]["stdout"])
        self.assertNotIn("persistedOutputPath", out["updatedToolOutput"])
        self.assertIsNone(self.send(self.bash("make", self.LOG, persistedOutputPath=path + ".gone")))

    def test_other_commands_are_left_alone(self):
        for command in ("cat make.log", "git diff", "echo make", "npm test -- --json", "pytest; cat out.txt"):
            self.assertIsNone(self.send(self.bash(command, self.LOG)), command)
        self.assertIsNone(self.send(self.bash("make", "short")))

    def test_cat_of_a_long_file_becomes_an_outline(self):
        with open(self.big) as fh:
            text = fh.read()
        os.makedirs(os.path.join(self.home, "sub"))
        for n, command in enumerate(("cat big.py", "cd sub; ls; cat ../big.py && echo ok", "cat 'big.py'; make")):
            event = dict(self.bash(command, "before\n" + text + "after"), cwd=self.home, session_id="c%d" % n)
            out = self.send(event)["updatedToolOutput"]["stdout"]
            self.assertTrue(out.startswith("before\n[llm-token-optimizer:") and out.endswith("after"), out[-80:])
            self.assertIn("L1-7 def f0(x)", out)
            self.assertNotIn("a = x + 1", out)
            self.assertIsNone(self.send(event))  # the second cat shows the file
        with open(self.big, "w") as fh:
            fh.write("\n\n" + text)
        self.assertIsNotNone(self.send(dict(self.bash("cat big.py", text.strip()), cwd=self.home, session_id="blank")))
        with open(self.big, "w", newline="") as fh:
            fh.write(text.replace("\n", "\r\n"))
        for n, shown in enumerate((text, text.replace("\n", "\r\n"))):
            self.assertIsNotNone(self.send(dict(self.bash("cat big.py", shown), cwd=self.home, session_id="crlf%d" % n)))
        for command in ("cat big.py | grep def", "cat big.py > x", "sed -n 1,400p big.py", "cat gone.py"):
            self.assertIsNone(self.send(dict(self.bash(command, text), cwd=self.home, session_id=command)), command)

    def test_cat_with_line_numbers_and_wildcards(self):
        rows = ["def f%d(a):" % (i // 5) if i % 5 == 0 else "    value_%d = a + %d" % (i, i) for i in range(1200)]
        path = os.path.join(self.home, "big.py")
        with open(path, "w") as fh:
            fh.write("\n".join(rows) + "\n")
        plain, numbered = "\n".join(rows), "\n".join("%6d\t%s" % (n, r) for n, r in enumerate(rows, 1))
        for i, (command, body) in enumerate((("cat -n big.py", numbered), ("nl -ba big.py && ls", numbered.strip() + "\nbig.py"),
                                             ("cat *.py", plain))):
            event = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "w%d" % i, "cwd": self.home,
                     "tool_input": {"command": command}, "tool_response": {"stdout": body, "stderr": ""}}
            out = self.send(event)
            self.assertIsNotNone(out, command)
            text = json.dumps(out)
            self.assertIn("here is its outline instead", text)
            self.assertNotIn("value_1199", text)
            self.assertIsNone(self.send(event), "asking again shows the file")

    def test_json_from_commands_and_apps(self):
        text = json.dumps([{"id": n, "name": "n%d" % n, "state": "open", "note": None} for n in range(90)], indent=2)

        def bash(command, body=text):
            return self.send({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "j", "cwd": self.home,
                              "tool_input": {"command": command}, "tool_response": {"stdout": body, "stderr": ""}})
        new = bash("curl -s https://example.com/items")["updatedToolOutput"]["stdout"]
        self.assertLess(len(new), len(text) / 3)
        self.assertIn('[89,"n89"]', new)
        self.assertIsNone(bash("cat items.json"), "a printed file keeps its exact text")
        app = {"hook_event_name": "PostToolUse", "tool_name": "mcp__crm__list", "session_id": "j", "cwd": self.home,
               "tool_input": {}, "tool_response": [{"type": "text", "text": text}, {"type": "image", "data": "x"}]}
        out = self.send(app)["updatedToolOutput"]
        self.assertIn('[89,"n89"]', out[0]["text"])
        self.assertEqual(out[1], {"type": "image", "data": "x"})
        app["tool_response"] = [{"type": "text", "text": "plain words " * 900}]
        self.assertIsNone(self.send(app))
        long = "dist/a.min.js:1:" + "x" * 9000 + "needle" + "y" * 9000
        new = bash("grep -rn 'needle' dist", long + "\nsrc/a.js:3:needle()")["updatedToolOutput"]["stdout"]
        self.assertIn("needleyyy", new)
        self.assertIn("src/a.js:3:needle()", new)
        self.assertLess(len(new), 1500)

    def test_plugin_stays_quiet_when_installed_by_hand(self):
        event = {"hook_event_name": "SessionStart", "source": "startup", "cwd": self.home}
        plugin = {"CLAUDE_PLUGIN_ROOT": "/x", "CLAUDE_PROJECT_DIR": self.home}
        self.assertIsNotNone(self.send(event, **plugin))
        run("hook.py", "--install", env=self.env)
        self.assertIsNone(self.send(event, **plugin))
        self.assertIsNotNone(self.send(event))

    def test_session_rules_are_short(self):
        out = self.send({"hook_event_name": "SessionStart", "source": "startup", "cwd": self.home})
        self.assertLess(ct.count_tokens(out["additionalContext"]), 200)

    def test_long_outline_ends_on_a_whole_line(self):
        with open(self.big, "w") as fh:
            fh.write("".join("def f%d(%s):\n%s\n" % (i, "x" * 200, "    a = 1\n" * 40) for i in range(90)))
        out = self.send(self.read())["permissionDecisionReason"]
        self.assertLess(len(out), 8500)
        lines = [ln for ln in out.split("\n") if ln.startswith("L")]
        self.assertIn("%d entries omitted" % (90 - len(lines)), out)

    def test_install_replaces_an_early_version(self):
        path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(path))
        old = {"matcher": "Read", "hooks": [{"type": "command", "command": '"python3" "/x/token-saver/scripts/hook.py"'}]}
        with open(path, "w") as fh:
            json.dump({"hooks": {"PreToolUse": [old]}}, fh)
        run("hook.py", "--install", env=self.env)
        with open(path) as fh:
            groups = json.load(fh)["hooks"]["PreToolUse"]
        self.assertEqual(len(groups), 1)
        self.assertNotIn("/x/", groups[0]["hooks"][0]["command"])

    def test_the_installed_command_runs_without_a_shell(self):
        run("hook.py", "--install", env=self.env)
        with open(os.path.join(self.home, ".claude", "settings.json")) as fh:
            handler = json.load(fh)["hooks"]["PreToolUse"][0]["hooks"][0]
        res = subprocess.run([handler["command"]] + handler["args"], input=json.dumps(self.read()), env=self.env, capture_output=True, text=True)
        self.assertIn("here is its outline instead", res.stdout, res.stderr)

    def test_compiled_scripts_are_kept_out_of_the_skill_folder(self):
        folder = os.path.join(self.home, "skill")
        shutil.copytree(SCRIPTS, folder, ignore=shutil.ignore_patterns("__pycache__"))
        res = subprocess.run([sys.executable, os.path.join(folder, "hook.py")], input=json.dumps(self.read()), env=self.env, capture_output=True, text=True)
        self.assertIn("here is its outline instead", res.stdout, res.stderr)
        self.assertFalse(os.path.exists(os.path.join(folder, "__pycache__")))
        self.assertTrue(os.path.isdir(os.path.join(self.home, ".cache", "llm-token-optimizer", "compiled")))
        if os.name != "nt":
            self.assertEqual(os.stat(os.path.join(self.home, ".cache", "llm-token-optimizer")).st_mode & 0o777, 0o700)

    def test_install_follows_the_config_folder(self):
        folder = os.path.join(self.home, "elsewhere")
        run("hook.py", "--install", env=dict(self.env, CLAUDE_CONFIG_DIR=folder))
        self.assertTrue(os.path.exists(os.path.join(folder, "settings.json")))

    def test_install_keeps_other_settings(self):
        path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(path))
        mine = {"model": "x", "hooks": {"PreToolUse": [{"matcher": "Read", "hooks": [{"type": "command", "command": "mine"}]}]}}
        with open(path, "w") as fh:
            json.dump(mine, fh)
        for _ in range(2):  # installing twice must not add it twice
            self.assertEqual(run("hook.py", "--install", env=self.env).returncode, 0)
        with open(path) as fh:
            data = json.load(fh)
        self.assertEqual([len(data["hooks"][k]) for k in ("PreToolUse", "PostToolUse")], [2, 1])
        run("hook.py", "--uninstall", env=self.env)
        with open(path) as fh:
            self.assertEqual(json.load(fh), mine)
        with open(path, "w") as fh:
            fh.write("{broken")
        self.assertNotEqual(run("hook.py", "--install", env=self.env).returncode, 0)
        with open(path) as fh:
            self.assertEqual(fh.read(), "{broken")


class HookMore(unittest.TestCase):
    setUp, send, read, bash = Hook.setUp, Hook.send, Hook.read, Hook.bash

    def power(self, command, stdout):
        return dict(self.bash(command, stdout), tool_name="PowerShell", cwd=self.home)

    def test_powershell_output_is_shortened(self):
        log = "\r\n".join("compiling module %d of 900 ok" % n for n in range(900))
        out = self.send(self.power("npm run build", log))["updatedToolOutput"]
        self.assertLess(len(out["stdout"]), 500)
        self.assertEqual(out["stderr"], "")
        self.assertIsNone(self.send(self.power("Get-Content build.log; npm test", log)))

    def test_get_content_gets_an_outline(self):
        with open(self.big) as fh:
            text = fh.read().replace("\n", "\r\n")
        for n, command in enumerate(("Get-Content big.py", "Get-Content -Raw -Path 'big.py'", 'gc "%s"' % self.big, "cat big.py -Encoding utf8")):
            event = dict(self.power(command, text), session_id="p%d" % n)
            self.assertIn("L1-7 def f0(x)", self.send(event)["updatedToolOutput"]["stdout"], command)
            self.assertIsNone(self.send(event), command)
        self.assertIsNone(self.send(dict(self.power("Get-Content big.py -Tail 900", text), session_id="t")))

    def diff(self, name, lines=400):
        return ("diff --git a/%s b/%s\nindex 1..2 100644\n--- a/%s\n+++ b/%s\n@@ -1,3 +1,400 @@\n" % ((name,) * 4)
                + "".join('+    "dep-%d": "sha512-%d",\n' % (n, n * 7919) for n in range(lines)))

    def test_lock_files_in_a_diff(self):
        code = self.diff("src/app.js", 30)
        text = self.diff("web/package-lock.json") + code + self.diff("yarn.lock") + "commit " + "a" * 40 + "\nAuthor: x\n\n    Message\n"
        out = self.send(self.bash("git log -p", text))["updatedToolOutput"]["stdout"]
        self.assertLess(len(out), len(code) + 1200)
        for part in (code, "[401 lines of web/package-lock.json not shown]", "Full output: ", "Author: x\n\n    Message"):
            self.assertIn(part, out)
        with open(re.search(r"Full output: (.+?)\]\n", out).group(1), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), text)

    def test_diffs_that_stay_whole(self):
        lock = self.diff("package-lock.json")
        self.assertIsNone(self.send(self.bash("git diff package-lock.json", lock)))
        self.assertIsNone(self.send(self.bash("git diff", self.diff("src/app.js"))))
        self.assertIsNone(self.send(self.bash("cat saved.patch", lock)))

    def test_small_events_skip_the_slow_imports(self):
        code = ("import sys, runpy, io, json\nsys.argv = ['hook.py']\n"
                "sys.stdin = type('S', (), {'buffer': io.BytesIO(json.dumps(%r).encode())})\n"
                "try: runpy.run_path(%r, run_name='__main__')\nexcept SystemExit: pass\nprint('skim' in sys.modules)")
        for event, loaded in ((self.bash("ls", "a"), "False"), (self.read(offset=5), "False"), (self.read(), "True")):
            res = subprocess.run([sys.executable, "-c", code % (event, os.path.join(SCRIPTS, "hook.py"))], env=self.env, capture_output=True, text=True)
            self.assertEqual(res.stdout.strip().split("\n")[-1], loaded, res.stderr)

    def test_deny_rules_with_a_drive_letter(self):
        drive, rest = os.path.splitdrive(os.path.realpath(self.big))
        if not drive:
            self.skipTest("only Windows has drive letters")
        os.makedirs(os.path.join(self.home, ".claude"))
        drive = "//" + drive[0].lower()
        for rule, shown in ((drive + rest.replace("\\", "/"), False), (drive + "/**", False), (drive + "/**/big.py", False), (drive + "/other/**", True)):
            with open(os.path.join(self.home, ".claude", "settings.json"), "w") as fh:
                json.dump({"permissions": {"deny": ["Read(%s)" % rule]}}, fh)
            self.assertEqual(bool(self.send(self.read(session=rule))), shown, rule)

    def test_wrong_setting_does_not_stop_the_hook(self):
        self.assertTrue(self.send(self.read(), LLM_TOKEN_OPTIMIZER_SECONDS="abc"))

    def test_more_ways_to_start_a_build(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import hook_logs as hook\n"
                "for line in sys.stdin.read().splitlines(): print(bool(hook.NOISY.search(line)))")
        yes = ["npm t", "npm --prefix app test", "yarn workspace web test", "pnpm -r build", "pnpm --filter web build", "pnpm exec tsc",
               "python.exe -m pytest", ".venv/Scripts/pytest.exe -q", ".venv/bin/pytest", "node_modules/.bin/jest", "./mvnw test", "cargo bench",
               "npm run build", "cd app && npm test", "CI=1 npm test"]
        no = ["npm view react", "npm --prefix app ls", "echo npm test", "ls node_modules/.bin/", "git status", "python app.py", "npm " + "--a b " * 5000]
        res = subprocess.run([sys.executable, "-c", code, SCRIPTS], input="\n".join(yes + no), env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(res.stdout.split(), ["True"] * len(yes) + ["False"] * len(no), res.stderr)

    def test_old_file_removed_by_another_session(self):
        code = ("import os, sys; sys.path.insert(0, sys.argv[1]); import hook_files as hook\n"
                "folder = hook.private_dir(os.path.join(hook.CACHE, 'output')); old = os.path.join(folder, 'a.log')\n"
                "open(old, 'w').close(); os.utime(old, (1, 1)); real = os.unlink\n"
                "def gone(path): real(path); raise FileNotFoundError(path)\n"
                "os.unlink = gone; hook.clean_up(); print(os.path.exists(old))")
        res = subprocess.run([sys.executable, "-c", code, SCRIPTS], env=self.env, capture_output=True, text=True)
        self.assertEqual(res.stdout.strip(), "False", res.stderr)

    def test_hidden_failure_is_left_alone(self):
        self.assertIsNone(self.send(self.bash("make | tail -900", Hook.LOG, hiddenRunFailure=True)))


class Documents(unittest.TestCase):
    def skim(self, name, *args):
        res = run("skim.py", os.path.join(HERE, "samples", name), *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def test_word(self):
        out = self.skim("report.docx")
        for part in ("# Office move", "# Budget | The total is 48,200 EUR.", "## Movers", "headings: 4"):
            self.assertIn(part, out)
        full = self.skim("report.docx", "--lines", "1-99")
        self.assertIn(r"| Item | Cost \| EUR |", full)
        self.assertIn("| Van | 1,240.50 |", full)
        self.assertNotIn("REMOVED", full)  # a tracked deletion
        section = self.skim("report.docx", "--show", "budget")
        self.assertIn("Book by 5 May", section)
        self.assertNotIn("lease", section)

    def word(self, parts, links="", sections="", settings=""):
        """The text of a small Word file. parts is {file name: text}, sections the sectPr elements of the body."""
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.docx")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("word/document.xml", "<w:document %s><w:body><w:p><w:r><w:t>Body clause only.</w:t></w:r></w:p>%s</w:body></w:document>" % (w, sections))
                z.writestr("word/_rels/document.xml.rels", links if "<" in links else "<Relationships>%s</Relationships>" % "".join(
                    '<Relationship Id="%s" Type="x/%s" Target="%s.xml"/>' % (n, n.rstrip("0123456789"), n) for n in links.split()))
                z.writestr("word/settings.xml", "<w:settings %s>%s</w:settings>" % (w, settings))
                for name, text in parts.items():
                    z.writestr("word/%s.xml" % name, text if text[:1] == "<" else "<w:hdr %s><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:hdr>" % (w, text))
            res = run("skim.py", path, "--lines", "1-99")
            self.assertEqual(res.returncode, 0, res.stderr)
            return res.stdout

    @staticmethod
    def section(*refs, more=""):
        return "<w:sectPr>%s%s</w:sectPr>" % ("".join('<w:%sReference w:type="%s" r:id="%s"/>' % (n.rstrip("0123456789"), kind, n) for kind, n in refs), more)

    def test_word_headers_and_footers(self):
        out = self.word({"header1": "CONFIDENTIAL - Effective date 1 January 2026", "footer1": "Page 1 - Contract ID ABC123"},
                        "header1 footer1", self.section(("default", "header1"), ("default", "footer1")))
        self.assertIn("Body clause only.", out)
        self.assertIn("# Headers and footers", out)
        self.assertIn("- [Header] CONFIDENTIAL - Effective date 1 January 2026", out)
        self.assertIn("- [Footer] Page 1 - Contract ID ABC123", out)

    def test_word_headers_of_first_and_even_pages_and_sections(self):
        parts = {"header1": "Same", "header2": "Cover", "header3": "Even", "header4": "Same", "header5": "Annex"}
        first = self.section(("default", "header1"), ("first", "header2"), ("even", "header3"), more="<w:titlePg/>")
        second = self.section(("default", "header4"), ("first", "header5"))
        out = self.word(parts, " ".join(parts), "<w:p><w:pPr>%s</w:pPr></w:p>%s" % (first, second), "<w:evenAndOddHeaders/>")
        self.assertIn("[Header in section 1, Header in section 2] Same", out)
        self.assertEqual(out.count("Same"), 1)
        self.assertIn("[Header of the first page in section 1] Cover", out)
        self.assertIn("[Header of even pages in section 1] Even", out)
        self.assertIn("[Header of the first page (switched off in Word) in section 2] Annex", out)

    def test_word_with_damaged_headers_is_still_read(self):
        ref = self.section(("default", "header1"))
        self.assertIn("[Header] Only here", self.word({"header1": "Only here"}, "<broken", ref))
        self.assertIn("[Header] Only here", self.word({"header1": "Only here"}, "", ref))
        for out in (self.word({}), self.word({"header1": " "}, "header1", ref)):
            self.assertIn("Body clause only.", out)
            self.assertNotIn("Headers", out)

    def test_word_says_which_header_could_not_be_read(self):
        both = self.section(("default", "header1"), ("default", "footer1"))
        lost = "WARNING, could not be read: %s."
        good = {"header1": "Good header", "footer1": "Good footer"}
        for parts, links, missing, kept in (
                (dict(good, header1="<broken"), "header1 footer1", "header", "[Footer] Good footer"),
                (dict(good, footer1="<broken"), "header1 footer1", "footer", "[Header] Good header"),
                ({"header1": "Good header"}, "header1 footer1", "footer", "[Header] Good header"),
                (good, "header1", "footer", "[Header] Good header"),
                ({}, "header1 footer1", "header", "Body clause only."),
                ({}, "", "footer", "Body clause only.")):
            out = self.word(parts, links, both)
            self.assertIn(lost % missing, out)
            self.assertIn(kept, out)
            self.assertIn("Body clause only.", out)
            self.assertNotIn("word/", out, "no names from inside the file")
        self.assertIn("the list that says which header", self.word(good, "<broken", both))
        two = "<w:p><w:pPr>%s</w:pPr></w:p>%s" % (self.section(("default", "header1")), self.section(("default", "header2"), ("first", "header3")))
        out = self.word({"header1": "One", "header2": "<broken", "header3": "Three"}, "header1 header2 header3", two)
        self.assertIn(lost % "header in section 2", out)
        self.assertIn("[Header in section 1] One", out)
        self.assertIn("Three", out)
        self.assertNotIn("WARNING", self.word(good, "header1 footer1", both))

    def test_excel(self):
        out = self.skim("orders.xlsx")
        self.assertIn("# Sheet: Orders | 31 rows", out)
        self.assertIn("# Sheet: Notes (hidden) | 3 rows", out)
        self.assertIn('2: 1,"Webb, Marcus",10.5,2025-03-02', out)
        notes = self.skim("orders.xlsx", "--show", "notes")
        self.assertIn("3: ,=SUM(Orders!C2:C9)", notes)
        self.assertIn("4: ZZ4=far", notes)

    def test_powerpoint(self):
        out = self.skim("deck.pptx", "--lines", "1-99")
        for part in ("# Slide 1: Results", "Sales rose 12%", "Notes: Thank the team", "# Slide 2: Plan", "| Q1 | Hire two |"):
            self.assertIn(part, out)
        self.assertIn("Hire two", self.skim("deck.pptx", "--show", "slide 2"))

    def test_notebook(self):
        out = self.skim("study.ipynb", "--lines", "1-99")
        for part in ("## Cell 2: total = 6 * 7", "42", "[picture not shown]"):
            self.assertIn(part, out)
        self.assertNotIn("QUJD", out)

    def test_pdf(self):
        res = run("skim.py", os.path.join(HERE, "samples", "manual.pdf"))
        if "pip install pypdf" in res.stderr:
            self.assertEqual(res.returncode, 1)
            self.skipTest("no PDF reader here")
        self.assertIn("Error E42 means low pressure.", res.stdout)
        self.assertIn("may be a scan", res.stdout)
        self.assertIn("E42", self.skim("manual.pdf", "--show", "page 2"))

    def test_find(self):
        out = self.skim("report.docx", "--find", "total is|lease")
        self.assertIn("The total is 48,200 EUR.", out)
        self.assertIn("The lease ends on 30 June.", out)
        self.assertIn("# Budget", out)
        self.assertNotIn("Movers", out)
        out = self.skim("orders.xlsx", "--find", ": 7,")
        self.assertIn("columns: 1: id,customer,amount,date", out)
        self.assertIn('8: 7,"Webb, Marcus",73.5,2025-03-08', out)
        self.assertIn("no match", self.skim("report.docx", "--find", "zzz"))
        self.assertIn("*", self.skim("report.docx", "--find", "a|(b") + "*")  # a broken pattern is not a crash

    def test_find_over_a_line_break(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.txt")
            with open(path, "w") as fh:
                fh.write("The notice\nperiod is long.\nEarly termi-\nnation costs more.\n")
            self.assertIn("notice period", run("skim.py", path, "--find", "notice period").stdout)
            self.assertIn("Early termination costs", run("skim.py", path, "--find", "termination").stdout)

    def test_find_in_a_folder(self):
        res = run("skim.py", os.path.join(HERE, "samples"), "--find", "hire two|48,200")
        self.assertIn("deck.pptx", res.stdout)
        self.assertIn("report.docx", res.stdout)
        self.assertNotIn("orders", res.stdout)

    def test_find_keeps_rare_terms_when_there_are_many_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.txt")
            with open(path, "w") as fh:
                fh.write("".join("line %d about travel and other things\n" % i for i in range(300))
                         + "Oslo limit is 75\n" + "travel: 1,240\n")
            out = run("skim.py", path, "--find", "travel|oslo").stdout
        self.assertIn("Oslo limit is 75", out)
        self.assertIn("travel: 1,240", out)
        self.assertIn("(travel: 301, oslo: 1)", out)
        self.assertLess(len(out.split("\n")), 20)

    def test_numbered_titles(self):
        for line in ("3.2 Costs", "[7.1.0] (2021-05-21)", "Article 4", "12. Payment terms", "13.2 Exceptions"):
            self.assertTrue(sk.NUMBERED.match(line), line)
        for line in ("the limit is 3.2 percent", "5 eggs and milk", "- item 4", "", "It rose by 4.5% in May."):
            self.assertFalse(sk.NUMBERED.match(line), line)

    def test_outline_shows_whole_levels(self):
        text = "# Book\n" + "".join("## Part %d\n" % i + "### Detail\ntext\n" * 12 for i in range(9))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.md")
            with open(path, "w") as fh:
                fh.write(text)
            out = run("skim.py", path).stdout
        self.assertIn("Part 8", out)
        self.assertNotIn("Detail", out)
        self.assertIn("108 entries omitted, all of them sub-headings", out)

    def test_damaged_files_give_a_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("report.docx", "orders.xlsx", "deck.pptx", "study.ipynb"):
                with open(os.path.join(HERE, "samples", name), "rb") as fh:
                    data = fh.read()
                path = os.path.join(tmp, name)
                with open(path, "wb") as fh:
                    fh.write(data[:len(data) // 2])
                res = run("skim.py", path)
                self.assertEqual(res.returncode, 1)
                self.assertNotIn("Traceback", res.stderr)


class Office(unittest.TestCase):
    """Facts that are stored outside the plain text: list numbers, comments, charts, footers and hidden rows."""
    SPACES = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
              'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
              'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
    CHART = ('<c:chartSpace><c:chart><c:title><a:p><a:r><a:t>Returns</a:t></a:r></a:p></c:title><c:ser><c:tx><c:pt idx="0"><c:v>Shop</c:v></c:pt></c:tx>'
             '<c:cat><c:pt idx="0"><c:v>Q1</c:v></c:pt><c:pt idx="1"><c:v>Q2</c:v></c:pt></c:cat>'
             '<c:val><c:pt idx="0"><c:v>41</c:v></c:pt><c:pt idx="1"><c:v>58</c:v></c:pt></c:val></c:ser></c:chart></c:chartSpace>')

    def office(self, name, parts, *args, script="skim.py"):
        """The output for an Office file made of {part name: XML}. Relationships are given as "id kind target" lines."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            with zipfile.ZipFile(path, "w") as z:
                for part, text in parts.items():
                    if part.endswith(".rels"):
                        text = "<Relationships>%s</Relationships>" % "".join(
                            '<Relationship Id="%s" Type="x/%s" Target="%s"%s/>' % (
                                *ln.split(), ' TargetMode="External"' if "://" in ln else "") for ln in text.split("\n"))
                    z.writestr(part, re.sub(r"^<([\w:]+)", r"<\1 " + self.SPACES, text, count=1))
            res = run(script, path, *(args or ("--lines", "1-99")))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def numbered(self, body, levels, nums='<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>', styles=""):
        rules = "".join('<w:lvl w:ilvl="%d"><w:start w:val="%d"/><w:numFmt w:val="%s"/><w:lvlText w:val="%s"/></w:lvl>' % level for level in levels)
        return self.office("a.docx", {
            "word/document.xml": "<w:document><w:body>%s</w:body></w:document>" % body, "word/styles.xml": "<w:styles>%s</w:styles>" % styles,
            "word/numbering.xml": '<w:numbering><w:abstractNum w:abstractNumId="0">%s</w:abstractNum>%s</w:numbering>' % (rules, nums)})

    @staticmethod
    def item(text, level=0, num=1):
        return ('<w:p><w:pPr><w:numPr><w:ilvl w:val="%d"/><w:numId w:val="%d"/></w:numPr></w:pPr><w:r><w:t>%s</w:t></w:r></w:p>' % (level, num, text))

    def test_word_clause_numbers(self):
        levels = [(0, 1, "decimal", "%1."), (1, 1, "decimal", "%1.%2"), (2, 1, "lowerLetter", "(%3)"), (3, 3, "upperRoman", "%4)")]
        body = "".join(self.item(*i) for i in (("Terms",), ("Use", 1), ("Liability",), ("Cap", 1), ("Limits", 1), ("fraud", 2), ("injury", 2), ("deep", 3), ("Term", 1), ("wilful", 2)))
        out = self.numbered(body, levels)
        for line in ("1. Terms", "1.1 Use", "2. Liability", "2.1 Cap", "2.2 Limits", "(a) fraud", "(b) injury", "III) deep", "2.3 Term", "(a) wilful"):
            self.assertRegex(out, r"(?m)\s%s$" % re.escape(line))

    def test_word_lists_that_start_again_or_have_no_number(self):
        nums = ('<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="0"/><w:lvlOverride w:ilvl="0">'
                '<w:startOverride w:val="5"/></w:lvlOverride></w:num>')
        body = "".join(self.item(*i) for i in (("one",), ("two",), ("five", 0, 2), ("six", 0, 2), ("dot", 1), ("unknown", 0, 9), ("none", 0, 0)))
        out = self.numbered(body, [(0, 1, "decimal", "%1)"), (1, 1, "bullet", "o")], nums)
        for line in ("1) one", "2) two", "5) five", "6) six", "- dot", "- unknown"):
            self.assertRegex(out, r"(?m)\s%s$" % re.escape(line))
        self.assertNotRegex(out, r"[-)] none")

    def test_word_numbers_from_styles_and_in_headings(self):
        styles = ('<w:style w:styleId="H"><w:name w:val="heading 1"/><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
                  '<w:style w:styleId="Own"><w:name w:val="Own"/><w:basedOn w:val="H"/></w:style>')
        line = '<w:p><w:pPr><w:pStyle w:val="%s"/></w:pPr><w:r><w:t>%s</w:t></w:r></w:p>'
        out = self.numbered(line % ("H", "Scope") + line % ("H", "Fees"), [(0, 1, "decimal", "Article %1")], styles=styles)
        self.assertIn("# Article 1 Scope", out)
        self.assertIn("# Article 2 Fees", out)

    def test_word_with_damaged_numbering_is_still_read(self):
        out = self.office("a.docx", {"word/document.xml": "<w:document><w:body>%s</w:body></w:document>" % self.item("Kept"), "word/numbering.xml": "<broken"})
        self.assertIn("Kept", out)
        self.assertIn("WARNING, could not be read: the numbers of numbered paragraphs", out)

    def test_word_links_and_charts(self):
        out = self.office("a.docx", {
            "word/document.xml": '<w:document><w:body><w:p><w:hyperlink r:id="r1"><w:r><w:t>the terms</w:t></w:r></w:hyperlink></w:p>'
                                 '<w:p><w:r><w:drawing><c:chart r:id="r2"/></w:drawing></w:r></w:p></w:body></w:document>',
            "word/_rels/document.xml.rels": "r1 hyperlink https://example.com/terms\nr2 chart charts/chart1.xml", "word/charts/chart1.xml": self.CHART})
        self.assertIn("the terms <https://example.com/terms>", out)
        self.assertIn("[Chart: Returns]", out)
        self.assertIn("Shop: Q1=41, Q2=58", out)

    def slides(self, **parts):
        shape = '<p:sp><p:nvSpPr><p:nvPr><p:ph type="%s"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>%s</a:t></a:r></a:p></p:txBody></p:sp>'
        slide = ('<p:sld><p:cSld><p:spTree>' + shape % ("title", "Plan") + shape % ("ftr", "Draft v3") + '<p:graphicFrame><c:chart r:id="r1"/></p:graphicFrame>'
                 '</p:spTree></p:cSld></p:sld>')
        return self.office("a.pptx", dict({
            "ppt/presentation.xml": '<p:presentation><p:sldIdLst>%s</p:sldIdLst></p:presentation>' % "".join('<p:sldId id="%d" r:id="s%d"/>' % (n, n) for n in (1, 2)),
            "ppt/_rels/presentation.xml.rels": "s1 slide slides/slide1.xml\ns2 slide slides/slide2.xml", "ppt/slides/slide1.xml": slide, "ppt/slides/slide2.xml": slide,
            "ppt/slides/_rels/slide1.xml.rels": "r1 chart ../charts/chart1.xml\nr2 comments ../comments/comment1.xml", "ppt/charts/chart1.xml": self.CHART,
            "ppt/comments/comment1.xml": "<p:cmLst><p:cm><p:text>Check this</p:text></p:cm></p:cmLst>"}, **parts))

    def test_slides_charts_comments_and_footers(self):
        out = self.slides()
        for part in ("[Chart: Returns]", "Shop: Q1=41, Q2=58", "Comment: Check this", "- [slide 1-2] Draft v3", "[A chart that could not be read]"):
            self.assertIn(part, out)
        self.assertEqual(out.count("Draft v3"), 1)

    def test_damaged_slide_parts_are_named(self):
        out = self.slides(**{"ppt/slides/slide2.xml": "<broken", "ppt/comments/comment1.xml": "<broken", "ppt/charts/chart1.xml": "<c:chartSpace/>"})
        self.assertIn("# Slide 1: Plan", out)
        self.assertIn("WARNING, the comments of this slide could not be read", out)
        self.assertIn("WARNING, the numbers of this chart could not be read", out)
        self.assertRegex(out, r"# Slide 2\n(.*\n)+?.*WARNING, this slide could not be read")

    def book(self, *args, script="skim.py", **parts):
        row = '<row r="%d"%s><c r="A%d" t="inlineStr"><is><t>%s</t></is></c><c r="B%d"%s><v>%s</v></c></row>'
        rows = '<row r="1"><c r="A1" t="inlineStr"><is><t>Item</t></is></c><c r="B1" t="inlineStr"><is><t>Rate</t></is></c></row>' + "".join(
            row % (n, ' hidden="1"' if n == 3 else "", n, name, n, ' s="1"', value) for n, name, value in ((2, "Desk", "0.075"), (3, "Lamp", "0.2"), (4, "Sofa", "0.1")))
        return self.office("a.xlsx", dict({
            "xl/workbook.xml": '<workbook><sheets>%s</sheets></workbook>' % "".join('<sheet name="%s" r:id="s%d"/>' % (n, k) for k, n in enumerate(("Prices", "Graph", "Old"), 1)),
            "xl/_rels/workbook.xml.rels": "s1 worksheet worksheets/sheet1.xml\ns2 chartsheet chartsheets/sheet1.xml\ns3 worksheet worksheets/sheet3.xml",
            "xl/styles.xml": '<styleSheet><cellXfs><xf numFmtId="0"/><xf numFmtId="10"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet1.xml": '<worksheet><cols><col min="2" max="2" hidden="1"/></cols><sheetData>%s</sheetData><hyperlinks><hyperlink ref="A2" r:id="r2"/></hyperlinks>'
                                        '<headerFooter><oddHeader>&amp;L&amp;"Arial,Bold"DRAFT &amp;&amp; secret&amp;RPage &amp;P</oddHeader></headerFooter></worksheet>' % rows,
            "xl/worksheets/_rels/sheet1.xml.rels": "r1 comments ../comments1.xml\nr2 hyperlink https://example.com/desk",
            "xl/comments1.xml": '<comments><commentList><comment ref="B2"><text><r><t>Only until </t></r><r><t>30 June</t></r></text></comment></commentList></comments>',
            "xl/worksheets/sheet3.xml": "<broken"}, **parts), *args, script=script)

    def test_sheet_notes(self):
        out = self.book()
        for part in ("Desk,0.075", "- Percentages in Excel, given here as fractions (0.075 is 7.5%): column B", "- Hidden rows, listed above like the others: 3",
                     "- Hidden columns, listed above like the others: B", "- Comment on B2: Only until 30 June", "- Link in A2: https://example.com/desk",
                     "- Print header: DRAFT & secret | Page", "# Sheet: Graph", "- Only a chart, no cells", "# Sheet: Old", "WARNING, this sheet could not be read"):
            self.assertIn(part, out)
        self.assertIn("# Sheet: Prices | 4 rows", self.book("--max", "40"))  # the notes are not counted as rows
        self.assertIn("comments or links of this sheet could not be read", self.book(**{"xl/comments1.xml": "<broken"}))

    def test_a_found_row_brings_its_comment(self):
        for out in (self.book("--find", "desk"), self.book("--lines", "2-3"), self.book("--where", "Item=Desk", script="table.py")):
            self.assertIn("Comment on B2: Only until 30 June", out)
        out = self.book("--find", "lamp|sofa")
        self.assertNotIn("Comment", out)
        self.assertEqual(out.count("(this row is hidden in Excel)"), 1)
        self.assertEqual(self.book("--find", "desk|until").count("Only until"), 1)  # not twice when it matches itself

    def test_a_found_paragraph_or_slide_brings_its_comment(self):
        parts = {"word/document.xml": '<w:document><w:body><w:p><w:r><w:t>Fee is 90</w:t><w:footnoteReference w:id="2"/><w:commentReference w:id="4"/></w:r></w:p>'
                                      '<w:p><w:r><w:t>Term is long</w:t></w:r></w:p></w:body></w:document>',
                 "word/footnotes.xml": '<w:footnotes><w:footnote w:id="2"><w:p><w:r><w:t>Net of tax</w:t></w:r></w:p></w:footnote></w:footnotes>',
                 "word/comments.xml": '<w:comments><w:comment w:id="4" w:author="Ana"><w:p><w:r><w:t>Agreed 80</w:t></w:r></w:p></w:comment></w:comments>'}
        for args in (("--find", "fee is"), ("--lines", "1-1")):
            out = self.office("a.docx", parts, *args)
            self.assertIn("Net of tax", out)
            self.assertIn("Ana: Agreed 80", out)
        self.assertNotIn("Agreed", self.office("a.docx", parts, "--find", "term"))
        out = self.office("a.docx", dict(parts, **{"word/comments.xml": "<broken"}))
        self.assertIn("Net of tax", out)
        self.assertIn("WARNING, could not be read: the comments", out)

    def test_scripts_run_without_the_script_folder_on_the_path(self):
        for name in ("skim", "table", "compress", "count_tokens", "hook", "documents"):
            res = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, name + ".py"), "--help"], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, name + res.stderr)

    def test_filled_in_pdf_forms(self):
        sys.path.insert(0, SCRIPTS)
        from documents import filled_in

        class Item(dict):
            def get_object(self):
                return self
        parent = Item({"/T": "person", "/FT": "/Tx", "/V": "Ana"})
        page = {"/Annots": [Item({"/Subtype": "/Widget", "/T": "city", "/FT": "/Tx", "/V": "Oslo"}), Item({"/Subtype": "/Widget", "/Parent": parent}),
                            Item({"/Subtype": "/Widget", "/T": "smoker", "/FT": "/Btn", "/V": "/Off"}), Item({"/Subtype": "/Widget", "/T": "empty", "/FT": "/Tx"}),
                            Item({"/Subtype": "/Text", "/Contents": "Check  the date"}), Item({"/Subtype": "/Link"})]}
        self.assertEqual(filled_in(page), ["[Form field] city: Oslo", "[Form field] person: Ana", "[Form field] smoker: not ticked", "[Note on this page] Check the date"])
        self.assertEqual(filled_in({}), [])
        self.assertIn("could not all be read", filled_in({"/Annots": [None]})[0])

    def test_merged_cells_count_for_all_their_rows(self):
        cell = '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>'
        rows = ('<row r="1">' + cell % ("A1", "Region") + cell % ("B1", "N") + '</row><row r="2">' + cell % ("A2", "North") + '<c r="B2"><v>3</v></c></row>'
                '<row r="3"><c r="B3"><v>4</v></c></row><row r="4">' + cell % ("A4", "South") + '<c r="B4"><v>5</v></c></row><row r="5">' + cell % ("A5", "East") + '</row>')
        page = {"xl/worksheets/sheet1.xml": '<worksheet><sheetData>%s</sheetData><mergeCells><mergeCell ref="A2:A3"/><mergeCell ref="B4:B5"/></mergeCells></worksheet>' % rows}
        out = self.book("--sum", "N", "--by", "Region", script="table.py", **page)
        self.assertIn("North: N = 7 | rows 2", out)
        self.assertIn("South: N = 5 | rows 1", out)
        self.assertIn("ALL GROUPS: N = 12", out)  # the merged amount counts once
        self.assertIn("2 of 4 rows match", self.book("--where", "Region=North", script="table.py", **page))
        self.assertIn("(a cell here is merged down to row 3", self.book("--find", "north", **page))

    def test_number_formats(self):
        styles = ('<styleSheet><numFmts><numFmt numFmtId="170" formatCode="[h]:mm"/><numFmt numFmtId="171" formatCode="00000"/>'
                  '<numFmt numFmtId="172" formatCode="#,##0.00\\ [$\u20ac-407]"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="170"/><xf numFmtId="171"/>'
                  '<xf numFmtId="172"/></cellXfs></styleSheet>')
        cells = "".join('<c r="%s1" s="%d"><v>%s</v></c>' % c for c in (("A", 1, "1.5"), ("B", 2, "1234"), ("C", 3, "12.5"), ("D", 0, "12345678901234567")))
        out = self.book(**{"xl/styles.xml": styles, "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="1">%s</row></sheetData></worksheet>' % cells})
        self.assertIn("1: 36:00:00,01234,12.5,12345678901234567", out)
        self.assertIn("- Currency in Excel: \u20ac in column C", out)

    def test_word_crossed_out_text_tick_boxes_and_powers(self):
        run_of = '<w:r><w:rPr>%s</w:rPr>%s</w:r>'
        body = ("<w:p>" + run_of % ("", "<w:t>Price </w:t>") + run_of % ("<w:strike/>", "<w:t>99</w:t>") + run_of % ('<w:strike w:val="0"/>', "<w:t> 80 per m</w:t>")
                + run_of % ('<w:vertAlign w:val="superscript"/>', "<w:t>2</w:t>") + run_of % ("", '<w:sym w:font="Wingdings" w:char="F0FE"/>') + "</w:p>")
        out = self.office("a.docx", {"word/document.xml": "<w:document><w:body>%s</w:body></w:document>" % body})
        self.assertIn("Price ~~99~~ 80 per m^2\u2612", out)

    ODF = ('xmlns:office="urn:o" xmlns:text="urn:t" xmlns:table="urn:b" xmlns:style="urn:s" xmlns:dc="urn:d" xmlns:draw="urn:w" xmlns:presentation="urn:p" xmlns:xlink="urn:x"')

    def odf(self, name, body, *args, styles="", script="skim.py"):
        kind = {"odt": "text", "ods": "spreadsheet", "odp": "presentation"}[name[-3:]]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("content.xml", "<office:document-content %s><office:automatic-styles>%s</office:automatic-styles><office:body><office:%s>%s</office:%s>"
                           "</office:body></office:document-content>" % (self.ODF, styles, kind, body, kind))
            res = run(script, path, *(args or ("--lines", "1-99")))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def test_libreoffice_text(self):
        styles = ('<text:list-style style:name="L"><text:list-level-style-number text:level="1" style:num-format="1" style:num-suffix="."/>'
                  '<text:list-level-style-number text:level="2" style:num-format="1" text:display-levels="2"/></text:list-style>'
                  '<style:style style:name="X"><style:text-properties style:text-line-through-style="solid"/></style:style>')
        item = "<text:list-item><text:p>%s</text:p>%s</text:list-item>"
        out = self.odf("a.odt", '<text:h text:outline-level="2">Terms</text:h><text:list text:style-name="L">' + item % ("One", "") + item % (
            "Two", "<text:list>" + item % ("Cap", "") + item % ("Limit", "") + "</text:list>") + '</text:list><text:p>Fee<text:s text:c="2"/><text:span text:style-name="X">90</text:span> 80'
            "<office:annotation><dc:creator>Ana</dc:creator><text:p>Check</text:p></office:annotation></text:p>", styles=styles)
        for part in ("## Terms", "1. One", "2. Two", "2.1 Cap", "2.2 Limit", "Fee  ~~90~~ 80 [comment by Ana: Check]"):
            self.assertIn(part, out)

    def test_libreoffice_sheet_and_slides(self):
        text = '<table:table-cell office:value-type="string"%s><text:p>%s</text:p></table:table-cell>'
        value = '<table:table-cell office:value-type="float" office:value="%s"><text:p>x</text:p></table:table-cell>'
        body = ('<table:table table:name="Data"><table:table-row>' + text % ("", "Region") + text % ("", "N") + "</table:table-row><table:table-row>"
                + text % (' table:number-rows-spanned="2"', "North") + value % 3 + '</table:table-row><table:table-row table:visibility="collapse"><table:covered-table-cell/>'
                + value % 4 + '</table:table-row><table:table-row table:number-rows-repeated="1048000"><table:table-cell/></table:table-row></table:table>')
        self.assertIn("North: N = 7 | rows 2", self.odf("a.ods", body, "--sum", "N", "--by", "Region", script="table.py"))
        self.assertIn("- Hidden rows, listed above like the others: 3", self.odf("a.ods", body))
        out = self.odf("a.odp", '<draw:page><draw:frame presentation:class="title"><draw:text-box><text:p>Plan</text:p></draw:text-box></draw:frame><draw:frame><draw:text-box>'
                                '<text:p>Body</text:p></draw:text-box></draw:frame></draw:page>')
        self.assertIn("# Slide 1: Plan", out)
        self.assertIn("Body", out)

    def test_mail_books_and_rtf(self):
        with tempfile.TemporaryDirectory() as tmp:
            def text(name, data):
                path = os.path.join(tmp, name)
                with open(path, "wb") as fh:
                    fh.write(data)
                return run("skim.py", path, "--lines", "1-99").stdout
            out = text("a.eml", b"From: a@example.com\nSubject: Offer\nContent-Type: text/html; charset=utf-8\n\n<style>x{}</style><h2>Price</h2><p>Was <s>90</s> 80 <a href='https://example.com/q'>terms</a></p>")
            for part in ("# E-mail: Offer", "## Price", "Was ~~90~~ 80 terms <https://example.com/q>"):
                self.assertIn(part, out)
            self.assertNotIn("x{}", out)
            out = text("a.rtf", rb"{\rtf1\ansi\ansicpg1252{\fonttbl{\f0 Arial;}}{\*\generator Secret;}Caf\'e9 \u8364? 5\par {\strike old} new\par}")
            self.assertIn("Caf\u00e9 \u20ac 5", out)
            self.assertIn("~~old~~ new", out)
            self.assertIn("ab\u00e9", text("b.rtf", rb"{\rtf1 ab\'e9"))  # cut off
            self.assertNotIn("Arial", out)
            self.assertNotIn("Secret", out)
            with zipfile.ZipFile(os.path.join(tmp, "a.epub"), "w") as z:
                z.writestr("META-INF/container.xml", '<container><rootfile full-path="b/c.opf"/></container>')
                z.writestr("b/c.opf", '<package><manifest><item id="i" href="one%20x.html"/></manifest><spine><itemref idref="i"/><itemref idref="gone"/></spine></package>')
                z.writestr("b/one x.html", "<html><head><title>no</title></head><body><h1>Start</h1><ol><li>first<li>second</ol></body></html>")
            out = run("skim.py", os.path.join(tmp, "a.epub"), "--lines", "1-99").stdout
            for part in ("# Start", "1. first", "2. second", "WARNING, a chapter is missing"):
                self.assertIn(part, out)
            with open(os.path.join(tmp, "a.doc"), "wb") as fh:
                fh.write(b"\xd0\xcf\x11\xe0\0\0")
            self.assertIn("Save or export it as .docx", run("skim.py", os.path.join(tmp, "a.doc")).stdout)

    def test_sums_say_that_rows_are_hidden(self):
        out = self.book("--sum", "Rate", script="table.py")
        self.assertIn("Rate = 0.375 | rows 3", out)
        self.assertIn("CAREFUL: 1 of these rows are hidden in Excel, and are included here", out)
        self.assertNotIn("CAREFUL", self.book("--sum", "Rate", "--where", "Item=Desk", script="table.py"))

    def test_document_types_are_refused(self):
        import zipfile
        for head, coding in (("<!--%s-->" % ("x" * 2100), "utf-8"), ('<?xml version="1.0" encoding="utf-16"?>', "utf-16")):
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "a.docx")
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr("word/document.xml", (head + '<!DOCTYPE w [<!ENTITY b "z">]><w>&b;</w>').encode(coding))
                res = run("skim.py", path)
            self.assertIn("unexpected XML", res.stderr)


class Table(unittest.TestCase):
    ROWS = ("Id,Day,Region,Amount\n1,2025-05-30,East,\"1,000.50\"\n2,2025-06-02,East,20\n3,2025-06-09,West,$5\n"
            "4,2025-07-01,east,(10)\n5,2025-07-02,West,n/a\nTotal,,,1015.50\n")

    def table(self, *args, rows=ROWS):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.csv")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(rows)
            res = run("table.py", path, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def test_sum_skips_totals_and_reports_odd_cells(self):
        out = self.table("--sum", "amount")
        self.assertIn("amount = 1015.50 | rows 4", out)
        self.assertIn("left out: 1 total", out)
        self.assertIn("NOT INCLUDED, not a plain number: 1 cells, such as row 6: n/a", out)

    def test_conditions(self):
        self.assertIn("Amount = 1010.50 | rows 3", self.table("--where", "Region=EAST", "--sum", "Amount"))
        for cond, n in (("Day=2025-06", 2), ("Day=2025-06*", 2), ("Day=2025", 5), ("Day>=2025-06", 4), ("Day<2025-07", 3),
                        ("Day<=2025-06", 3), ("Amount>5", 2), ("Amount<=5", 2), ("Region!=East", 2), ("Region~es", 2)):
            self.assertIn("%d of 5 rows match" % n, self.table("--where", cond), cond)
        self.assertIn("Region holds, for example: East, West", self.table("--where", "Region=North"))

    def test_groups(self):
        out = self.table("--sum", "Amount", "--by", "Day:month")
        self.assertIn("2025-06: Amount = 25 ", out)
        self.assertIn("ALL GROUPS: Amount = 1015.50", out)
        many = "Id,N\n" + "".join("%d,1\n" % i for i in range(100))
        self.assertIn("ONLY 60 OF 100 GROUPS SHOWN", self.table("--by", "Id", "--sum", "N", rows=many).split("\n")[0])

    def test_currencies_are_not_mixed(self):
        rows = "A,N\nx,$100\ny,\u20ac200\nz,\u20ac5\n"
        self.assertIn("NOT ADDED UP: N mixes currencies ($, \u20ac)", self.table("--sum", "N", rows=rows))
        self.assertIn("N = 205 | rows 2", self.table("--sum", "N", "--where", "N~\u20ac", rows=rows))
        rows = "N,Currency\n1,EUR\n2,USD\n"
        self.assertIn("CAREFUL: these rows have several currencies (EUR, USD)", self.table("--sum", "N", rows=rows))
        self.assertNotIn("CAREFUL", self.table("--sum", "N", "--by", "currency", rows=rows))

    def test_small_numbers_are_not_rounded_away(self):
        self.assertIn("N = 0.004 | rows 1 | average 0.004 |", self.table("--sum", "N", rows="A,N\nx,0.004\n"))
        self.assertIn("N = 10 | rows 3 | average 3.33 | lowest 0.30 |", self.table("--sum", "N", rows="A,N\nx,0.3\ny,4.2\nz,5.5\n"))

    def test_unclear_numbers_are_not_guessed(self):
        self.assertIn("2 cells", self.table("--sum", "N", rows="A,N\nx,\"1.240,50\"\ny,5%\nz,3.25\n"))  # both kinds of decimal sign
        self.assertIn("CAREFUL: numbers such as 1.500 may be thousands", self.table("--sum", "N", rows="A,N\nx,1.500\ny,2.250\n"))

    def test_numbers_of_other_countries(self):
        out = self.table("--sum", "N", rows="A;N\nx;1.240,50\ny;2,5\nz;1.000\n")
        self.assertIn("N = 2243 | rows 3", out)
        self.assertIn("decimal comma", out)
        self.assertIn("2 of 3 rows match", self.table("--where", "N>2,5", rows="A;N\nx;1.240,50\ny;2,5\nz;1.000\n"))
        self.assertIn("N = 1240.50 | rows 2", self.table("--sum", "N", rows="A,N\nx,1 200.50\ny,40 EUR\n"))
        self.assertIn("mixes currencies (EUR, USD)", self.table("--sum", "N", rows="A,N\nx,5 EUR\ny,USD 3\n"))

    def test_dates_of_other_countries(self):
        rows = "D,N\n03/06/2025,1\n13/06/2025,2\n2025-06-05,4\nJun 7 2025,8\n09.06.2025,16\n"
        self.assertIn("N = 30 | rows 4", self.table("--where", "D>=2025-06-04", "--sum", "N", rows=rows))
        self.assertIn("2025-06: N = 31 ", self.table("--by", "D:month", "--sum", "N", rows=rows))
        self.assertIn("2025-03: N = 3 ", self.table("--by", "D:month", "--sum", "N", rows="D,N\n03/06/2025,1\n03/16/2025,2\n"))
        unclear = "D,N\n03/06/2025,1\n04/06/2025,2\n"
        self.assertIn("2025-06: N = 3 ", self.table("--by", "D:month", "--sum", "N", "--dates", "day-first", rows=unclear))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.csv")
            with open(path, "w") as fh:
                fh.write(unclear)
            self.assertIn("not clear whether the day or the month comes first", run("table.py", path, "--where", "D>=2025-06-01").stderr)
        self.assertIn("NOT COMPARED, left out: 1 cells in D, such as soon", self.table("--where", "D>=2025-01-01", rows="D,N\n2025-06-01,1\nsoon,2\n"))

    def test_groups_that_may_be_one(self):
        out = self.table("--by", "A", "--sum", "N", rows="A,N\nx,1\nX,2\n,3\n")
        self.assertIn("differ only in capitals or spaces: x / X", out)
        self.assertIn("CAREFUL: 1 rows have no A", out)

    def test_excel(self):
        res = run("table.py", os.path.join(HERE, "samples", "orders.xlsx"), "--where", "date=2025-03-08", "--sum", "amount")
        self.assertIn("amount = 73.50 | rows 1", res.stdout)
        res = run("table.py", os.path.join(HERE, "samples", "orders.xlsx"), "--sum", "price")
        self.assertEqual(res.returncode, 1)
        self.assertIn("customer", res.stderr)


class TableTraps(unittest.TestCase):
    """Files whose sum is easy to get wrong without noticing."""
    table = Table.table

    def test_named_subtotals(self):
        rows = "Region,Item,Total\nEast,a,100\nEast,b,200\nEast Total,,300\nWest,c,300\nWest Total,,300\nGrand Total,,600\n"
        out = self.table("--sum", "Total", rows=rows)
        self.assertIn("Total = 600 | rows 3", out)
        self.assertIn("(East Total, West Total, Grand Total)", out)
        self.assertIn("Total = 300 | rows 2", self.table("--sum", "Total", rows="Item,Total\na,100\nb,200\nTotal 2025,300\n"))
        self.assertIn("Amt = 30 | rows 2", self.table("--sum", "Amt", rows="Region,Item,Amt\nEast,a,10\nEast,b,20\nEast,Total,30\n"))

    def test_customer_called_total_stays(self):
        out = self.table("--sum", "Amt", rows="Customer,Amt\nAcme,100\nTotal Energies,70\nBolt,30\n")
        self.assertIn("Amt = 200 | rows 3", out)
        self.assertIn("could be totals: Total Energies", out)

    def test_many_named_rows_are_fast(self):
        rows = "Customer,Amt\n" + "Total Energies,7\nAcme,5\n" * 15000
        began = time.time()
        self.assertIn("Amt = 180000 | rows 30000", self.table("--sum", "Amt", rows=rows))
        self.assertLess(time.time() - began, 20)

    def test_decimal_comma_with_three_places(self):
        self.assertIn("W = 0.375 ", self.table("--sum", "W", rows="n;W\na;0,125\nb;0,250\n"))
        self.assertIn("may be decimals", self.table("--sum", "W", rows="n;W\na;1,234\nb;2,500\n"))
        self.assertNotIn("may be decimals", self.table("--sum", "W", rows='n,W\na,"1,234"\nb,"2,500"\n'))

    def test_indian_numbers(self):
        out = self.table("--sum", "Amt", rows='n,Amt\na,"1,00,000"\nb,"\u20b92,50,000.50"\nc,\u20b9500\n')
        self.assertIn("Amt = 350500.50 | rows 3", out)
        self.assertIn("Amt = 1500 | rows 2", self.table("--sum", "Amt", rows='n,Amt\na,Rs. 500\nb,"Rs 1,000"\n'))

    def test_codes_are_not_numbers(self):
        rows = "Code,V\n007,1\n7,2\n1E5,3\n100000,4\n"
        for code, line in (("007", "2,007,1"), ("7", "3,7,2"), ("1E5", "4,1E5,3"), ("100000", "5,100000,4")):
            out = self.table("--where", "Code=" + code, rows=rows)
            self.assertIn("1 of 4 rows match", out)
            self.assertIn(line, out)


class Reading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = lambda name: os.path.join(tmp.name, name)

    def write(self, name, text):
        with open(self.path(name), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return self.path(name)

    def test_mail_without_end_of_head(self):
        for head in ("<head><title>x</title><style>p{}</style><body>", "<head><title>x</title>", "<head><title>x</title></head>"):
            mail = "Subject: S\nMIME-Version: 1.0\nContent-Type: text/html\n\n<html>%s<p>The price is 500</p></html>\n" % head
            out = run("documents.py", self.write("m.eml", mail)).stdout
            self.assertIn("The price is 500", out, head)
            self.assertNotIn("p{}", out)

    def test_moved_text_is_given_once(self):
        def p(kind, text):
            return "<w:p><w:%s><w:r><w:t>%s</w:t></w:r></w:%s></w:p>" % (kind, text, kind)
        with zipfile.ZipFile(self.path("a.docx"), "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                       + p("moveFrom", "Clause") + p("ins", "Middle") + p("moveTo", "Clause") + "</w:body></w:document>")
        self.assertEqual(run("documents.py", self.path("a.docx")).stdout.split(), ["Middle", "Clause"])

    def test_find_takes_the_grep_way_to_write_or(self):
        path = self.write("a.md", "# A\nalpha\n\n# B\nbeta\n")
        self.assertEqual(run("skim.py", path, "--find", r"alpha\|beta").stdout, run("skim.py", path, "--find", "alpha|beta").stdout)
        self.assertIn("a|b", run("skim.py", self.write("b.txt", "a|b\na\n"), "--find", r"a\|b").stdout)

    def test_find_stops_a_pattern_that_never_ends(self):
        path = self.write("a.txt", "a" * 40 + "!\n")
        res = run("skim.py", path, "--find", "(a+)+$", env=dict(os.environ, LLM_TOKEN_OPTIMIZER_SECONDS="1"), timeout=30)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("simpler pattern", res.stderr)
        self.assertIn("aaa!", run("skim.py", path, "--find", "(a)+!").stdout)

    def test_definitions_inside_match(self):  # before Python 3.10 the file does not parse and is matched by pattern
        self.assertIn("def one()", run("skim.py", self.write("m.py", "match x:\n    case 1:\n        def one(): pass\n")).stdout)

    def test_tidy_reads_utf16_and_reports_errors(self):
        with open(self.path("a.json"), "wb") as fh:
            fh.write('{"a": 1}'.encode("utf-16"))
        self.assertEqual(run("tidy.py", self.path("a.json")).stdout.strip(), '{"a":1}')
        res = run("tidy.py", self.path("none.json"))
        self.assertEqual((res.returncode, "Traceback" in res.stderr), (1, False))

    def test_progress_bars(self):
        text = "\r".join("Loading %d%%" % n for n in range(100)) + "\nbar 1\rERROR: disk full\rbar 2\nend\n"
        out = run("compress.py", "-", "--as", "log", "--level", "1", stdin=text).stdout
        self.assertEqual(c.compress_log(text, 1, []), "Loading 99%\nERROR: disk full\nbar 2\nend")
        self.assertIn("ERROR: disk full", out)

    def test_price_by_model(self):
        self.assertIn("$2.00 per 1M", run("count_tokens.py", "-", "--model", "sonnet", stdin="hi").stdout)


class LongLogs(unittest.TestCase):
    IMPORTANT = ("Segmentation fault (core dumped)", "Coverage 61% is below the 80% threshold", "2 tests did not run", "peer dependency left-pad@1 not met",
                 "Process ended with SIGSEGV", "0xC0000005: Access violation reading location 0x0", "Bus error", "Test Suites: 3 were not executed",
                 "ERESOLVE could not resolve", "react-dom@18 requires a peer of react@^18 but none is installed", "unmet peer react@17",
                 "main.c:4:1: error: expected ';'", "Unhandled promise rejection", "FATAL EXCEPTION: main", "Deployment failed, rolling back to v41",
                 "3 high severity vulnerabilities", "CVE-2024-1234 in libfoo", "Migration 0042 was not applied", "DATABASE_URL is not set",
                 "SECRET_KEY is required", "AssertionError: 4 != 5", "Port 8080 is already in use", "Bundle size exceeds the limit of 250 kB",
                 "Node 14 is unsupported", "No tests found", "Lines: 71% (under the minimum of 75%)")

    def test_important_lines_stay(self):
        words = "alpha bravo carton delta engine folder garden harbor island jacket kitchen ladder market number orange pencil".split()

        def filler(start):  # every line has another shape, so that only the strictest level shortens it
            return "\n".join(" ".join(words[(i * k + k) % 16] for k in range(1, 4 + i % 7)) + " " + words[i % 16] * (i % 3 + 1) for i in range(start, start + 400))
        for line in self.IMPORTANT:
            log = filler(1) + "\n" + line + "\n" + filler(500)
            short = c.compress_log(log, 3, [])
            self.assertLess(len(short), 0.2 * len(log))
            self.assertIn(line, short)
            at = log.split("\n").index(line)
            self.assertIn(log.split("\n")[at - 1], short, "the line before it")
            self.assertIn(log.split("\n")[at + 1], short, "the line after it")

    def test_ordinary_lines_are_still_cut(self):
        for line in ("Coverage 91% of lines", "copied 14 files", "note that caching is on", "compiled over 40 modules", "using port 8080", "applied 3 migrations"):
            self.assertIsNone(logs.TROUBLE.search(line), line)


class Tidy(unittest.TestCase):
    @staticmethod
    def cells(row):
        """Parse one row, with a marker for each empty place."""
        text, quoted, before, i = "", False, "[", 0
        while i < len(row):
            ch = row[i]
            if quoted:
                text, i = text + ch, i + 1
                if ch == "\\":
                    text, i = text + row[i], i + 1
                quoted = ch != '"'
                before = ch
                continue
            if ch in ",]" and before == "," or ch == "," and before == "[":
                text += '"(no such field)"'
            quoted, before, text, i = ch == '"', ch, text + ch, i + 1
        return json.loads(text)

    def rebuild(self, text):
        """Read tidy's output back into the original value."""
        lines, tables, head = text.split("\n"), {}, None
        i = 0
        if lines[0][0] in "{[":
            head, i = json.loads(lines[0]), 1
        while i < len(lines):
            name, count = lines[i].split(", an empty place")[0].rsplit(": ", 1)
            count, fixed, columns = int(count.split()[0]), {}, []
            i += 1
            if i < len(lines) and lines[i].startswith("the same in every record: "):
                fixed, i = json.loads(lines[i].split(": ", 1)[1]), i + 1
            rows = [[]] * count
            if i < len(lines) and lines[i][0] == "[":
                columns, rows, i = json.loads(lines[i]), [self.cells(r) for r in lines[i + 1:i + 1 + count]], i + 1 + count
            tables[name] = []
            for row in rows:
                record = {}
                for key, value in list(fixed.items()) + list(zip(columns, row)):
                    if value == "(no such field)":
                        continue
                    at = record
                    for part in key.split(".")[:-1]:
                        at = at.setdefault(part, {})
                    at[key.split(".")[-1]] = value
                tables[name].append(record)

        def fill(v, path):
            if v == "see table %s below" % path:
                return tables[path]
            return {k: fill(x, "%s.%s" % (path, k) if path else k) for k, x in v.items()} if isinstance(v, dict) else v
        return tables["list"] if head is None else fill(head, "")

    def test_no_data_is_lost(self):
        import random
        rnd = random.Random(5)
        values = [None, True, 0, -7, 2.5, 10 ** 20, "", "a,b\n\"c\"", "caf\u00e9", [], {}, [1, {"x": 1}], {"p": 1, "q": {"r": "s"}}]
        for case in range(300):
            shape = {"k%d" % n: rnd.choice(values) for n in range(rnd.randint(1, 6))}
            rows = [{k: v if rnd.random() < 0.7 else (dict(v, p=rnd.random()) if isinstance(v, dict) and v else rnd.choice(values))
                     for k, v in shape.items()} for _ in range(rnd.randint(5, 9))]
            if case % 3 == 0:  # leave a field out here and there
                rows = [{k: v for n, (k, v) in enumerate(r.items()) if n == 0 or rnd.random() < 0.8} for r in rows]
            data = rnd.choice([rows, {"total": 3, "items": rows, "meta": {"next": None, "more": rows}}])
            text = tidy.tidy(json.dumps(data, indent=2))
            self.assertEqual(json.dumps(self.rebuild(text), sort_keys=True), json.dumps(data, sort_keys=True))

    def test_unsafe_json_is_left_alone(self):
        for text in ('{"a": 1, "a": 2}', '{"a": "\ue000"}', '{"a": NaN}', "not json"):
            self.assertIsNone(tidy.tidy(text), text)

    def test_numbers_keep_their_digits(self):
        text = '{"a": 1.10, "b": -0, "c": 1E5, "e": 1e400, "d": 123456789012345678901234567890.5}'
        self.assertEqual(tidy.tidy(text), text.replace(" ", ""))
        rows = "[%s]" % ", ".join('{"id": %d, "price": %d.90}' % (n, n) for n in range(6))
        self.assertIn('["id","price"]\n[0,0.90]\n[1,1.90]', tidy.tidy(rows))

    def test_missing_fields_are_empty_places(self):
        rows = [dict({"id": n, "state": "s%d" % n, "note": None}, **({"tag": n} if n % 3 else {})) for n in range(9)]
        out = tidy.tidy(json.dumps(rows)).split("\n")
        self.assertIn("an empty place means the record has no such field", out[0])
        self.assertEqual(out[1:5], ['the same in every record: {"note":null}', '["id","state","tag"]', '[0,"s0",]', '[1,"s1",1]'])
        unlike = [{"k%d" % n: n} for n in range(9)]
        self.assertEqual(json.loads(tidy.tidy(json.dumps(unlike))), unlike)

    def test_tables_never_share_a_name(self):
        rows = [{"id": n} for n in range(6)]
        out = tidy.tidy(json.dumps({"a.b": rows, "a": {"b": rows}}))
        self.assertIn("\na.b: 6 records", out)
        self.assertIn("\na.b (2): 6 records", out)
        self.assertIn('"see table a.b (2) below"', out)

    def test_json_lines(self):
        text = "\n".join('{"id": %d, "state": "up"}' % n for n in range(6))
        self.assertIn('the same in every record: {"state":"up"}', tidy.tidy(text))


class Plugin(unittest.TestCase):
    def test_files_agree(self):
        root = os.path.dirname(HERE)
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as fh:
            plugin = json.load(fh)
        self.assertTrue(os.path.exists(os.path.join(root, plugin["skills"][0], "SKILL.md")))
        with open(os.path.join(root, "hooks", "hooks.json")) as fh:
            hooks = json.load(fh)["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "PreToolUse", "PostToolUse"})
        self.assertIn("llm-token-optimizer/scripts/hook.py", hooks["PreToolUse"][0]["hooks"][0]["command"])


    def test_package_matches_the_source(self):
        script = os.path.join(os.path.dirname(HERE), "tools", "package.py")
        res = subprocess.run([sys.executable, script, "--check"], capture_output=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_the_command_works_in_every_shell(self):
        root = os.path.dirname(HERE)
        with open(os.path.join(root, "hooks", "hooks.json")) as fh:
            commands = {h["command"] for groups in json.load(fh)["hooks"].values() for g in groups for h in g["hooks"]}
        self.assertEqual(len(commands), 1)
        command = commands.pop()
        event = json.dumps(Hook.bash(None, "npm test", "compiling module 1 ok\n" * 900))
        shells = [["sh", "-c", command]]
        if os.name == "nt":  # Claude Code writes the placeholder in this way for PowerShell
            shells = [["powershell", "-NoProfile", "-NonInteractive", "-Command", command.replace("${CLAUDE_PLUGIN_ROOT}", "${env:CLAUDE_PLUGIN_ROOT}")]]
            git = os.path.join(os.environ.get("ProgramFiles", ""), "Git", "bin", "bash.exe")
            shells += [[git, "-c", command]] if os.path.exists(git) else []
        with tempfile.TemporaryDirectory() as home:
            for shell in shells:
                res = subprocess.run(shell, input=event, capture_output=True, text=True, env=dict(
                    os.environ, CLAUDE_PLUGIN_ROOT=root, HOME=home, USERPROFILE=home))
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("901 lines shortened", json.loads(res.stdout)["hookSpecificOutput"]["updatedToolOutput"]["stdout"], shell[0])

    def test_release_notes(self):
        root = os.path.dirname(HERE)
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as fh:
            version = json.load(fh)["version"]
        for tag, code in (("v" + version, 0), ("v0.0.1", 1)):
            res = subprocess.run([sys.executable, os.path.join(root, "tools", "notes.py"), tag], capture_output=True, encoding="utf-8")
            self.assertEqual(res.returncode, code, res.stderr)

    def test_both_ways_to_install_watch_the_same_tools(self):
        with open(os.path.join(os.path.dirname(HERE), "hooks", "hooks.json")) as fh:
            matcher = json.load(fh)["hooks"]["PostToolUse"][0]["matcher"]
        with open(os.path.join(SCRIPTS, "hook_install.py"), encoding="utf-8") as fh:
            self.assertIn('("PostToolUse", "%s")' % matcher, fh.read())


class Benchmarks(unittest.TestCase):
    def test_readme_matches_the_raw_data(self):
        script = os.path.join(os.path.dirname(HERE), "benchmarks", "tables.py")
        res = subprocess.run([sys.executable, script, "--check"], capture_output=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)


class Audit(unittest.TestCase):
    def test_report(self):
        def ask(n, name, args):
            use = {"input_tokens": 10, "cache_read_input_tokens": 1000 * n, "output_tokens": 5}
            row = {"type": "assistant", "message": {"id": "m%d" % n, "model": "x", "usage": use, "content": [
                {"type": "tool_use", "id": "t%d" % n, "name": name, "input": args}]}}
            return [row, row]  # Claude Code repeats usage on every row of one request

        def answer(n, text):
            return [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t%d" % n, "content": text}]}}]

        body = "\n".join("%d\tline of source code" % i for i in range(300))
        rows = (ask(1, "Read", {"file_path": "/a.py"}) + answer(1, body) + ask(2, "Read", {"file_path": "/a.py"})
                + answer(2, body) + ask(3, "Bash", {"command": "make"}) + answer(3, Hook.LOG)
                + ask(4, "Skill", {"skill": "docs"}) + answer(4, "Launching")
                + [{"type": "user", "isMeta": True, "sourceToolUseID": "t4", "message": {"content": [{"type": "text", "text": "word " * 4000}]}}])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.jsonl")
            with open(path, "w") as fh:
                fh.write("\n".join(json.dumps(r) for r in rows) + "\n{broken\n")
            res = run("audit.py", path)
        self.assertEqual(res.returncode, 0, res.stderr)
        for want in ("requests: 4 | largest context: 4,010", "40 new, 0 written to cache, 10,000 read from cache | output: 20",
                     "repeated 1x with the same result: Read /a.py", "whole file read, 300 lines", "could be cut from this log: Bash make",
                     "Skill docs", "unreadable lines skipped: 1"):
            self.assertIn(want, res.stdout)


class Count(unittest.TestCase):
    def test_folder_is_sorted(self):
        out = run("count_tokens.py", SKILL, "--price", "10").stdout
        nums = [int(ln.split()[0]) for ln in out.splitlines()[1:] if ln.split()[0].isdigit()]
        self.assertEqual(nums[:-1], sorted(nums[:-1], reverse=True))
        self.assertEqual(nums[-1], sum(nums[:-1]))

    def test_stdin_and_help(self):
        self.assertIn("words:      2", run("count_tokens.py", "-", stdin="hello world").stdout)
        for script in ("count_tokens.py", "skim.py", "compress.py", "audit.py", "hook.py"):
            self.assertEqual(run(script, "--help").returncode, 0)
        for script in ("count_tokens.py", "skim.py", "compress.py", "audit.py"):
            self.assertNotEqual(run(script, "/no/such/file").returncode, 0)

    def test_long_prompts_on_haiku_cost_more(self):
        text = "word " * 100000
        self.assertIn("CAREFUL", run("count_tokens.py", "-", "--model", "haiku", stdin=text).stdout)
        for args in (["--model", "sonnet"], ["--model", "haiku", "--price", "1"]):
            self.assertNotIn("CAREFUL", run("count_tokens.py", "-", *args, stdin=text).stdout)

    def test_skill_file(self):
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as fh:
            self.assertLess(len(fh.readlines()), 150)


if __name__ == "__main__":
    unittest.main()
