"""The hook on long command output: build and test logs, and lock files in a diff."""
import os
import re

from hook_common import limit
from logs import compress_log

# Commands whose output is a log. Anything else, such as a diff, is left alone.
NOISY = re.compile(
    r"(?:^|[;&|(]\s*|\b(?:sudo|time|timeout\s+\S+|env|npx|uv run|poetry run|python3?(?:\.exe)?\s+-m)\s+|\s*\w+=\S*\s+)"
    r"(?:[^\s;&|()]*[/\\]\.?(?:bin|Scripts)[/\\])?"  # .venv/bin/pytest, node_modules/.bin/jest
    # Options and a workspace name may stand before the npm command: npm --prefix app test
    r"(?:(?:npm|pnpm|yarn|bun)\s+(?:(?:workspace\s+\S+|-[\w-]+(?:=\S+|\s+(?!(?:i|install|ci|add|run|test|build|audit|t)\s)[^\s;&|-][^\s;&|]*)?)\s+){0,6}"
    r"(?:i|install|ci|add|run|test|t|build|audit|exec\s+(?:tsc|eslint|jest|vitest|vite|webpack|playwright))\b|"
    r"pip3?\s+install|uv\s+(?:sync|pip)|"
    r"pytest|unittest|tox|nox|jest|vitest|mocha|playwright|cypress|cargo\s+(?:build|test|check|clippy|run|bench)|"
    r"go\s+(?:build|test|vet|mod|generate)|make|cmake|ninja|bazel|(?:\./)?mvnw?|(?:\./)?gradlew?|tsc|webpack|vite|eslint|"
    r"docker(?:\s+compose|-compose)?\s+(?:build|logs|up|pull)|kubectl\s+logs|terraform\s+(?:init|plan|apply)|"
    r"gradle|sbt|phpunit|rspec|bunx|composer\s+(?:install|update|require)|poetry\s+(?:install|update|add)|(?:conda|mamba)\s+install|"
    r"deno\s+test|turbo\s+\w+|nx\s+\w+|mix\s+(?:test|compile|deps\.get)|next\s+build|flutter\s+(?:build|test|pub)|ansible-playbook|"
    r"helm\s+(?:install|upgrade)|(?:winget|choco|scoop)\s+(?:install|upgrade|update)|python3?\s+manage\.py\s+test|"
    r"journalctl|dmesg|apt(?:-get)?\s+\w+|brew\s+\w+|bundle\s+\w+|dotnet\s+\w+|swift\s+(?:build|test)|xcodebuild)\b", re.M)
VERBATIM = re.compile(r"\b(?:cat|sed|awk|jq|diff|git\s+(?:diff|show|log|blame)|curl|compress\.py|Get-Content|Select-String)\b|--json\b|<<|"
                      r"(?:^|[;&|(]\s*)(?:gc|type|sls)\s", re.M)


def shrink_output(command, stdout):
    """Return (compressed output, what was done to it), or None if it should be left alone."""
    if len(stdout) < limit("LLM_TOKEN_OPTIMIZER_CHARS", 8000) or not NOISY.search(command) or VERBATIM.search(command):
        return None
    short, done = compress_log(stdout, 2, []), "Runs of similar lines were cut, and progress bars drawn over, nothing else"
    if len(short) > limit("LLM_TOKEN_OPTIMIZER_CHARS", 8000):
        short = compress_log(stdout, 3, [])
        done = ("Kept: the start, the end, and lines that look like errors or warnings with the lines around them. "
                "Other lines were cut, so search the full output if the cause is not here")
    return (short, done) if len(short) < 0.7 * len(stdout) else None


GIT_DIFF = re.compile(r"\bgit\s+(?:-\S+\s+)*(?:-C\s+\S+\s+)?(?:diff|show|log|stash\s+show)\b")
MADE_BY_TOOLS = re.compile(
    r"(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lock|deno\.lock|Cargo\.lock|poetry\.lock|uv\.lock|"
    r"pdm\.lock|Pipfile\.lock|composer\.lock|Gemfile\.lock|Podfile\.lock|pubspec\.lock|mix\.lock|flake\.lock|packages\.lock\.json|go\.sum|"
    r"[^/]+\.min\.(?:js|css)|[^/]+\.(?:js|css)\.map)$")


def fold_diffs(command, stdout):
    """(a diff without the lines of lock files and minified files, what was done), or None."""
    if len(stdout) < 3000 or not GIT_DIFF.search(command):
        return None
    out, folded, name, hidden = [], [], None, 0

    def close():
        nonlocal hidden
        if hidden:
            out.append("[%d lines of %s not shown]" % (hidden, name))
            folded.append(name)
        hidden = 0
    for line in stdout.split("\n"):
        m = re.match(r"diff --git a/.+ b/(.+?)\r?$", line)
        if m:
            close()
            name = m.group(1) if MADE_BY_TOOLS.search(m.group(1)) and os.path.basename(m.group(1)) not in command else None
        elif name and (line[:1] in (" ", "+", "-", "@", "\\") and not re.match(r"(?:---|\+\+\+) ", line)):
            hidden += 1
            continue
        elif name and not re.match(r"(?:index|new|deleted|old|similarity|rename|copy|Binary|---|\+\+\+)\b|(?:---|\+\+\+) ", line):
            close()
            name = None  # the diff is over: the next commit, or what another command printed
        out.append(line)
    close()
    if not folded:
        return None
    return "\n".join(out), "the changes in %d generated file%s are left out (%s)" % (
        len(folded), "" if len(folded) == 1 else "s", ", ".join(list(dict.fromkeys(folded))[:5]))
