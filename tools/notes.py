"""Prints the part of CHANGELOG.md about one version, for its release.

  python tools/notes.py v1.9.0

Fails if the tag, plugin.json and CHANGELOG.md do not name the same version.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip())
    version = sys.argv[1][1:] if sys.argv[1].startswith("v") else sys.argv[1]
    with open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
        plugin = json.load(fh)["version"]
    if plugin != version:
        sys.exit("plugin.json has version %s, not %s" % (plugin, version))
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
        m = re.search(r"(?ms)^## %s \([^\n]*\n(.*?)(?=^## |\Z)" % re.escape(version), fh.read())
    if not m or not m.group(1).strip():
        sys.exit("CHANGELOG.md has nothing about version %s" % version)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(m.group(1).strip())


if __name__ == "__main__":
    main()
