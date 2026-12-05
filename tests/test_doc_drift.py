"""Fail if AGENTS.md or README names a missing script, command, or repo path."""

import json
import os
import re
import shlex
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ("AGENTS.md", "README.md")
SOURCE_SUFFIXES = {".py", ".sh", ".bash", ".yml", ".yaml", ".toml", ".txt", ".ini", ".cfg", ".md"}
PROJECT_MANIFESTS = {
    "package.json", "pyproject.toml", "Makefile", "makefile", "Cargo.toml",
    "go.mod", "composer.json", "Pipfile", "justfile",
}
SHELL_FENCES = {"sh", "bash", "shell"}
PACKAGE_MANAGERS = {"npm", "pnpm", "yarn", "bun"}
SKIP_NPM = {"install", "ci", "exec", "init", "cache", "config", "explore", "help", "ping"}
FENCE_RE = re.compile(r"^[ \t]*```([^\n`]*)\n(.*?)^[ \t]*```[ \t]*$", re.M | re.S)
INLINE_RE = re.compile(r"`([^`\n]+)`")


def gitignore_dirs(root):
    path = root / ".gitignore"
    if not path.is_file():
        return set()
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.strip().rstrip("/")
        if entry and not entry.startswith(("#", "!")) and "/" not in entry and not any(ch in entry for ch in "*?["):
            names.add(entry)
    return names


def repo_paths(root):
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        if ".git" in dirnames:
            dirnames.remove(".git")
        current = Path(dirpath)
        found.extend(current / name for name in dirnames + filenames)
    return found


def clean_token(raw):
    token = raw.strip().strip("`").strip().rstrip(".,:;")
    if token.startswith("./"):
        token = token[2:]
    return token.rstrip("/")


def is_candidate(root, token, ignored):
    if not token or token.startswith(("-", "~", "#", "/")) or "://" in token:
        return False
    if any(ch in token for ch in " \t*?$<>|"):
        return False
    first = token.split("/", 1)[0]
    if first in ignored or (first.startswith(".") and not (root / first).exists()):
        return False
    suffix = Path(token.split("/")[-1]).suffix.lower()
    has_slash = "/" in token
    if has_slash and (suffix or (root / first).exists()):
        return True
    return (not has_slash) and (suffix in SOURCE_SUFFIXES or token in PROJECT_MANIFESTS)


def reference_exists(root, token, paths):
    if (root / token).exists():
        return True
    parts = tuple(token.split("/"))
    return any(path.relative_to(root).parts[-len(parts):] == parts for path in paths)


def missing_path(doc, token, command=None):
    if command:
        detail = f"command `{command}` references missing path `{token}`"
    else:
        detail = f"backticked path `{token}` does not exist"
    return f"{doc}: {detail}. Fix: add `{token}` or remove the reference from {doc}."


def add(errors, message):
    if message not in errors:
        errors.append(message)


def check_known_runner(doc, command, parts, errors):
    prog = parts[0]
    if prog in PACKAGE_MANAGERS and len(parts) > 1:
        script = parts[2] if parts[1] in {"run", "run-script"} and len(parts) > 2 else parts[1]
        if not script.startswith("-") and script not in SKIP_NPM:
            pkg = ROOT / "package.json"
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {}) if pkg.is_file() else {}
            if script not in scripts:
                add(errors, (
                    f"{doc}: command `{command}` names missing script `{script}`. "
                    f"Fix: define `{script}` in package.json or remove the command from {doc}."
                ))
    if prog != "make":
        return
    makefile = ROOT / "Makefile"
    targets = [part for part in parts[1:] if not part.startswith("-") and "=" not in part]
    text = makefile.read_text(encoding="utf-8") if makefile.is_file() else ""
    missing = [target for target in targets if not re.search(rf"(?m)^{re.escape(target)}:", text)]
    if not makefile.is_file() or missing:
        shown = ", ".join(missing) if missing else "Makefile"
        add(errors, (
            f"{doc}: command `{command}` names missing make target `{shown}`. "
            f"Fix: add it to Makefile or remove the command from {doc}."
        ))


def check_command(doc, command, root, paths, ignored, errors):
    try:
        parts = shlex.split(command, posix=True)
    except ValueError:
        add(errors, (
            f"{doc}: command `{command}` could not be parsed. "
            f"Fix: quote it so the doc-drift test can read it, or remove it from {doc}."
        ))
        return
    if not parts:
        return
    check_known_runner(doc, command, parts, errors)
    for index, part in enumerate(parts):
        if part in {"-s", "--start-directory"} and index + 1 < len(parts):
            start = clean_token(parts[index + 1])
            if start and not (root / start).exists():
                add(errors, missing_path(doc, start, command))
        token = clean_token(part)
        if is_candidate(root, token, ignored) and not reference_exists(root, token, paths):
            add(errors, missing_path(doc, token, command))


def collect_errors(root):
    errors = []
    ignored = gitignore_dirs(root)
    paths = repo_paths(root)
    for name in DOCS:
        file = root / name
        if not file.is_file():
            add(errors, f"{name}: file is missing. Fix: add {name} or stop referencing it.")
            continue
        fences = []

        def remember(match, found=fences):
            info = match.group(1).strip()
            found.append((info.split()[0] if info else "", match.group(2)))
            return ""

        remainder = FENCE_RE.sub(remember, file.read_text(encoding="utf-8"))
        for lang, body in fences:
            if lang not in SHELL_FENCES:
                continue
            for line in body.splitlines():
                command = line.strip()
                if command and not command.startswith("#"):
                    check_command(name, command, root, paths, ignored, errors)
        for match in INLINE_RE.finditer(remainder):
            span = match.group(1).strip()
            if not span:
                continue
            if any(ch.isspace() for ch in span):
                check_command(name, span, root, paths, ignored, errors)
                continue
            token = clean_token(span)
            if is_candidate(root, token, ignored) and not reference_exists(root, token, paths):
                add(errors, missing_path(name, token))
    return errors


class DocDriftTests(unittest.TestCase):
    def test_agents_and_readme_references_exist(self):
        errors = collect_errors(ROOT)
        if errors:
            self.fail("\n".join(errors))
