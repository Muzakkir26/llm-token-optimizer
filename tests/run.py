"""Runs all tests, several at a time. Most of them start scripts, so this takes a fraction of the time.

  python tests/run.py        all tests
  python tests/run.py 2      two at a time
"""
import os
import re
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def run(group):
    return subprocess.run([sys.executable, "-m", "unittest"] + group, cwd=HERE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")


def main():
    every = list(names(unittest.defaultTestLoader.discover(HERE)))
    at_once = int(sys.argv[1]) if len(sys.argv) > 1 else max(1, min(6, (os.cpu_count() or 2) - 1))
    parts = min(len(every), 5 * at_once)
    failed = done = 0
    with ThreadPoolExecutor(at_once) as pool:
        for result in pool.map(run, [every[n::parts] for n in range(parts)]):
            count = re.search(r"(?m)^Ran (\d+) tests?", result.stdout)
            done += int(count.group(1)) if count else 0
            if result.returncode:
                failed += 1
                print(result.stdout)
    print("%d of %d tests ran, %s" % (done, len(every), "some FAILED, see above" if failed else "all passed"))
    sys.exit(1 if failed or done != len(every) or not every else 0)


if __name__ == "__main__":
    main()
