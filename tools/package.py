"""Builds llm-token-optimizer.skill, the file to upload in the app.

  python tools/package.py           build it
  python tools/package.py --check   fail if it does not match the source

The same source always gives the same file, on every system.
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "llm-token-optimizer"
TARGET = os.path.join(ROOT, NAME + ".skill")


def sources():
    """{path in the package: content}, with Unix line endings."""
    found = {}
    for base, folders, files in os.walk(os.path.join(ROOT, NAME)):
        folders[:] = sorted(d for d in folders if d != "__pycache__")
        for file in sorted(f for f in files if not f.endswith(".pyc")):
            path = os.path.join(base, file)
            with open(path, "rb") as fh:
                found[os.path.relpath(path, ROOT).replace(os.sep, "/")] = fh.read().replace(b"\r\n", b"\n")
    return found


def main():
    files = sources()
    if "--check" in sys.argv[1:]:
        with zipfile.ZipFile(TARGET) as z:
            packed = {n: z.read(n).replace(b"\r\n", b"\n") for n in z.namelist() if not n.endswith("/")}
        different = sorted(n for n in files.keys() | packed.keys() if files.get(n) != packed.get(n))
        sys.exit("%s.skill is out of date: %s. Run tools/package.py" % (NAME, ", ".join(different)) if different else 0)
    with zipfile.ZipFile(TARGET, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system, info.compress_type = 3, zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if data.startswith(b"#!") else 0o644) << 16
            z.writestr(info, data)
    print("%s: %d files" % (TARGET, len(files)))


if __name__ == "__main__":
    main()
