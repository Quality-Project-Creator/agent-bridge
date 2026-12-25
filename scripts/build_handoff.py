#!/usr/bin/env python3
"""Build an agent handoff package from a manifest.

    python3 build_handoff.py MANIFEST [--out ZIP] [--dry-run]

The manifest is one JSON object written by the agent: an eight-section
checkpoint plus the project files and folders that belong in the package.
This script turns it into one zip:

    <name>/HANDOFF.md     the eight sections, then what the package contains
    <name>/handoff.json   the manifest as the agent wrote it
    <name>/project/...    the listed files and folders

Standard library only (Python 3.8+). One JSON summary is printed on stdout.
Exit codes: 0 success, 1 environment error, 2 manifest error.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import stat
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

# The eight Checkpoint sections, in protocol order: (manifest key, heading).
SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("goal", "Goal"),
    ("constraints_and_preferences", "Constraints & Preferences"),
    ("completed_work", "Completed Work"),
    ("current_state", "Current State"),
    ("blockers", "Blockers"),
    ("key_decisions", "Key Decisions"),
    ("pending_user_asks", "Pending User Asks"),
    ("critical_context_and_relevant_files", "Critical Context & Relevant Files"),
)
SECTION_KEYS = frozenset(key for key, _ in SECTIONS)
TOP_LEVEL_KEYS = frozenset(
    {
        "title",
        "agent",
        "created_at",
        "project_root",
        "checkpoint",
        "files",
        "exclude",
        "output",
        "max_file_mb",
        "max_total_mb",
        "include_secrets",
    }
)
ENTRY_KEYS = frozenset({"path", "note", "exclude"})

# Skipped inside listed folders. A file listed on its own is never pattern-excluded.
DEFAULT_EXCLUDE: Tuple[str, ...] = (
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".ipynb_checkpoints",
    ".DS_Store",
    "Thumbs.db",
    "*.pyc",
    "*.pyo",
)

# File names that usually carry credentials. Skipped unless explicitly allowed.
SECRET_PATTERNS: Tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    "credentials.json",
    "secrets.json",
)
SECRET_EXCEPTIONS: Tuple[str, ...] = (".env.example", ".env.sample", ".env.template")

# Already-compressed formats: deflating them again costs CPU and saves nothing.
STORED_SUFFIXES: Tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".avif",
    ".heic",
    ".heif",
    ".jxl",
    ".mp3",
    ".m4a",
    ".aac",
    ".ogg",
    ".opus",
    ".flac",
    ".mp4",
    ".m4v",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".zip",
    ".gz",
    ".tgz",
    ".bz2",
    ".xz",
    ".zst",
    ".7z",
    ".rar",
    ".jar",
    ".war",
    ".whl",
    ".apk",
    ".ipa",
    ".dmg",
    ".iso",
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
    ".odt",
    ".ods",
    ".odp",
    ".epub",
    ".woff",
    ".woff2",
)

DEFAULT_MAX_FILE_MB = 50.0
DEFAULT_MAX_TOTAL_MB = 200.0
MB = 1024 * 1024
COPY_CHUNK = 1024 * 1024
SMALL_FILE_BYTES = 1 << 20  # at or below this, read the file whole and write it in one call
ZIP64_LIMIT = 1 << 31

FENCE_OPEN = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
FENCE_CLOSE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")
HEADING = re.compile(r"^\s{0,3}#{1,2}\s")


class ManifestError(Exception):
    """The manifest is wrong in a way the agent can fix."""


class Entry(NamedTuple):
    raw: str
    note: str
    exclude: Optional[List[str]]
    path: Optional[Path] = None


class Item(NamedTuple):
    archive: str  # path inside the package
    source: str
    display: str
    size: int
    mtime: float
    mode: int
    entry: int  # index of the manifest entry it came from


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:40].strip("-") or "handoff"


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def archive_rel(path: Path, root: Path) -> str:
    """Path inside the package: relative to the root, or to the filesystem anchor."""
    if is_inside(path, root):
        return path.relative_to(root).as_posix()
    try:
        return path.relative_to(path.anchor).as_posix()
    except ValueError:
        return path.name


def _join_globs(patterns: Sequence[str]) -> Optional[re.Pattern]:
    return re.compile("|".join(fnmatch.translate(pattern) for pattern in patterns)) if patterns else None


def compile_patterns(patterns: Sequence[str]) -> Tuple[Optional[re.Pattern], Optional[re.Pattern]]:
    """One regex for names and one for relative paths, so a file costs two matches, not one per pattern."""
    if not patterns:
        return None, None
    return _join_globs(patterns), _join_globs([pattern for pattern in patterns if "/" in pattern])


def match_pattern(
    matchers: Tuple[Optional[re.Pattern], Optional[re.Pattern]], patterns: Sequence[str], name: str, rel: str
) -> Optional[str]:
    name_re, path_re = matchers
    if name_re is None or not (name_re.match(name) or (path_re is not None and path_re.match(rel))):
        return None
    for pattern in patterns:  # rare: a match happened, find which pattern to report
        if fnmatch.fnmatchcase(name, pattern) or ("/" in pattern and fnmatch.fnmatchcase(rel, pattern)):
            return pattern
    return None


DEFAULT_MATCHERS = compile_patterns(DEFAULT_EXCLUDE)
SECRET_RE = _join_globs(SECRET_PATTERNS)
SECRET_OK_RE = _join_globs(SECRET_EXCEPTIONS)


def is_secret(name: str) -> bool:
    return not SECRET_OK_RE.match(name) and SECRET_RE.match(name) is not None


# --- manifest validation -----------------------------------------------------


def load_manifest(path: Path) -> Tuple[dict, str]:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc.strerror or exc}") from None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ManifestError(
            f"{path.name} is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from None
    if not isinstance(data, dict):
        raise ManifestError("the manifest must be a JSON object")
    return data, raw


def reject_unknown(data: dict, allowed: frozenset, where: str) -> None:
    unknown = sorted(key for key in data if key not in allowed)
    if unknown:
        raise ManifestError(
            f"unknown key(s) in {where}: {', '.join(unknown)}; allowed: {', '.join(sorted(allowed))}"
        )


def opt_str(data: dict, key: str, where: str = "") -> Optional[str]:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ManifestError(f'{where}"{key}" must be a string')
    return value.strip() or None


def opt_number(data: dict, key: str, default: float) -> float:
    value = data.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise ManifestError(f'"{key}" must be a number greater than 0')
    return float(value)


def opt_bool(data: dict, key: str, default: bool) -> bool:
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ManifestError(f'"{key}" must be true or false')
    return value


def opt_patterns(data: dict, key: str, where: str = "") -> Optional[List[str]]:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ManifestError(f'{where}"{key}" must be a list of non-empty strings')
    return [item.strip() for item in value]


def normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", key.lower().replace("&", " and ")).strip("_")


def render_section(value: object, where: str) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        lines: List[str] = []
        for index, item in enumerate(value):
            if not isinstance(item, str):
                raise ManifestError(f"{where}[{index}] must be a string")
            first, *rest = item.strip().splitlines() or [""]
            if not first.strip():
                continue
            lines.append(f"- {first}")
            lines.extend(f"  {line}".rstrip() for line in rest)
        return "\n".join(lines)
    raise ManifestError(f"{where} must be a string or a list of strings")


def read_checkpoint(data: dict) -> Dict[str, str]:
    checkpoint = data.get("checkpoint")
    if checkpoint is None:
        raise ManifestError('"checkpoint" is required: the eight sections are the handoff')
    if not isinstance(checkpoint, dict):
        raise ManifestError('"checkpoint" must be an object with the eight section keys')
    sections: Dict[str, str] = {}
    origins: Dict[str, str] = {}
    for key, value in checkpoint.items():
        normalized = normalize_key(key)
        if normalized not in SECTION_KEYS:
            valid = ", ".join(section for section, _ in SECTIONS)
            raise ManifestError(f'unknown checkpoint section "{key}"; valid keys: {valid}')
        if normalized in sections:
            raise ManifestError(f'checkpoint section "{key}" repeats "{origins[normalized]}"')
        sections[normalized] = render_section(value, f'checkpoint."{key}"')
        origins[normalized] = key
    return sections


def read_entries(data: dict, fallback_exclude: Optional[List[str]]) -> List[Entry]:
    if "files" not in data:
        raise ManifestError('"files" is required: list the project files and folders (use [] for none)')
    items = data["files"]
    if not isinstance(items, list):
        raise ManifestError('"files" must be a list')
    entries: List[Entry] = []
    for index, item in enumerate(items):
        where = f"files[{index}]"
        if isinstance(item, str):
            if not item.strip():
                raise ManifestError(f"{where} is an empty string")
            entries.append(Entry(item.strip(), "", fallback_exclude))
        elif isinstance(item, dict):
            reject_unknown(item, ENTRY_KEYS, where)
            path = opt_str(item, "path", f"{where}.")
            if path is None:
                raise ManifestError(f'{where} needs a non-empty "path"')
            note = opt_str(item, "note", f"{where}.") or ""
            own = opt_patterns(item, "exclude", f"{where}.")
            entries.append(Entry(path, note, own if own is not None else fallback_exclude))
        else:
            raise ManifestError(f'{where} must be a path string or an object with "path"')
    return entries


def resolve_root(data: dict, manifest_path: Path) -> Path:
    raw = opt_str(data, "project_root")
    root = manifest_path.parent if raw is None else Path(raw).expanduser()
    if not root.is_absolute():
        root = manifest_path.parent / root
    root = Path(os.path.abspath(root))
    if not root.is_dir():
        raise ManifestError(f"project_root is not a folder: {root}")
    return root


def resolve_entries(entries: List[Entry], root: Path) -> List[Entry]:
    resolved: List[Entry] = []
    missing: List[str] = []
    for entry in entries:
        path = Path(entry.raw).expanduser()
        path = Path(os.path.abspath(path if path.is_absolute() else root / path))
        if not os.path.lexists(path):
            missing.append(entry.raw)
        resolved.append(entry._replace(path=path))
    if missing:
        raise ManifestError("path(s) listed in files do not exist: " + ", ".join(missing))
    return resolved


def resolve_output(cli_out: Optional[str], manifest_out: Optional[str], manifest_path: Path, title: str) -> Path:
    if cli_out:
        out, base = Path(cli_out).expanduser(), Path.cwd()
    elif manifest_out:
        out, base = Path(manifest_out).expanduser(), manifest_path.parent
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        out, base = Path(f"handoff-{slugify(title)}-{stamp}.zip"), manifest_path.parent
    out = Path(os.path.abspath(out if out.is_absolute() else base / out))
    if out.suffix.lower() != ".zip":
        out = out.with_name(out.name + ".zip")
    if out.is_dir():
        raise ManifestError(f"output path is a folder: {out}")
    return out


# --- collecting and writing files ---------------------------------------------


def zip_time(mtime: float) -> Tuple[int, int, int, int, int, int]:
    year, month, day, hour, minute, second = time.localtime(mtime)[:6]
    return (max(year, 1980), month, day, hour, minute, second)


class Package:
    """Collects the files of one package while applying the safety defaults."""

    def __init__(
        self,
        root: Path,
        manifest_path: Path,
        out_path: Path,
        max_file: float,
        max_total: float,
        allow_secrets: bool,
    ) -> None:
        self.root = root
        self.root_real = Path(os.path.realpath(root))  # symlink targets are compared against this
        self.manifest_str = str(manifest_path)
        self.out_str = str(out_path)
        self.max_file = max_file
        self.max_total = max_total
        self.allow_secrets = allow_secrets
        self.items: List[Item] = []
        self.counts: List[int] = []  # packaged files per manifest entry
        self.owners: Dict[str, str] = {}
        self.folders: Set[str] = set()
        self.skipped: List[Tuple[str, str]] = []  # (source, reason)
        self.excluded: Dict[str, List[str]] = {}  # pattern -> sources
        self.total = 0

    def display(self, path: Path) -> str:
        if is_inside(path, self.root):
            return path.relative_to(self.root).as_posix()
        return path.as_posix()

    def skip(self, display: str, reason: str) -> None:
        self.skipped.append((display, reason))

    def exclude(self, pattern: str, display: str) -> None:
        self.excluded.setdefault(pattern, []).append(display)

    def reserve(self, archive: str, display: str) -> Optional[str]:
        if archive in self.owners:
            return f"already packaged from {self.owners[archive]}"
        if archive in self.folders:
            return "a folder with this path is already in the package"
        cut = archive.rfind("/")
        while cut > 0:
            if archive[:cut] in self.owners:
                return f"conflicts with the file packaged from {self.owners[archive[:cut]]}"
            cut = archive.rfind("/", 0, cut)
        self.owners[archive] = display
        cut = archive.rfind("/")
        while cut > 0:
            self.folders.add(archive[:cut])
            cut = archive.rfind("/", 0, cut)
        return None

    def add_file(self, source: str, display: str, archive: str, entry: int) -> bool:
        # The manifest ships as handoff.json; the zip cannot contain itself.
        if source == self.manifest_str or source == self.out_str:
            return False
        if not self.allow_secrets and is_secret(os.path.basename(source)):
            self.skip(display, "looks like a secret (use --allow-secrets or include_secrets to package it)")
            return False
        try:
            info = os.stat(source)
        except OSError as exc:
            self.skip(display, f"cannot read: {exc.strerror or exc}")
            return False
        if not stat.S_ISREG(info.st_mode):
            self.skip(display, "not a regular file")
            return False
        if info.st_size > self.max_file:
            self.skip(display, f"larger than max_file_mb ({human_size(self.max_file)})")
            return False
        if self.total + info.st_size > self.max_total:
            self.skip(display, f"would exceed max_total_mb ({human_size(self.max_total)})")
            return False
        conflict = self.reserve(archive, display)
        if conflict:
            self.skip(display, conflict)
            return False
        self.items.append(Item(archive, source, display, info.st_size, info.st_mtime, stat.S_IMODE(info.st_mode), entry))
        self.counts[entry] += 1
        self.total += info.st_size
        return True

    def add_path(self, source: str, display: str, archive: str, entry: int) -> bool:
        if os.path.islink(source):
            target = os.path.realpath(source)
            if not os.path.exists(target):
                self.skip(display, "broken symlink")
                return False
            if not is_inside(Path(target), self.root_real):
                self.skip(display, "symlink target is outside project_root")
                return False
        return self.add_file(source, display, archive, entry)

    def add_entry(self, entry: Entry, index: int) -> None:
        """Collect one listed file or folder."""
        path = str(entry.path)
        if os.path.islink(path) and os.path.isdir(path):
            self.skip(self.display(entry.path), "symlinked folder is not followed")
            return
        base = archive_rel(entry.path, self.root)
        if not os.path.isdir(path):
            self.add_path(path, self.display(entry.path), base, index)
            return
        patterns = DEFAULT_EXCLUDE if entry.exclude is None else entry.exclude
        matchers = DEFAULT_MATCHERS if entry.exclude is None else compile_patterns(patterns)

        def on_error(exc: OSError) -> None:
            if exc.filename:
                self.skip(self.display(Path(exc.filename)), f"cannot read folder: {exc.strerror or exc}")

        for dirpath, dirnames, filenames in os.walk(path, onerror=on_error):
            rel_dir = os.path.relpath(dirpath, path)
            prefix = "" if rel_dir == "." else rel_dir.replace(os.sep, "/") + "/"
            shown_dir = self.display(Path(dirpath))
            shown_prefix = "" if shown_dir == "." else shown_dir + "/"
            if not dirnames and not filenames:
                self.skip(shown_dir, "empty folder")
                continue
            kept: List[str] = []
            for name in dirnames:
                shown = shown_prefix + name
                pattern = match_pattern(matchers, patterns, name, prefix + name)
                if pattern:
                    self.exclude(pattern, shown)
                elif os.path.islink(os.path.join(dirpath, name)):
                    self.skip(shown, "symlinked folder is not followed")
                else:
                    kept.append(name)
            dirnames[:] = kept
            for name in sorted(filenames):
                shown = shown_prefix + name
                rel = prefix + name
                pattern = match_pattern(matchers, patterns, name, rel)
                if pattern:
                    self.exclude(pattern, shown)
                    continue
                self.add_path(os.path.join(dirpath, name), shown, rel if base in ("", ".") else f"{base}/{rel}", index)

    def drop(self, item: Item, reason: str) -> None:
        """Leave out a file that turned out to be unreadable while writing."""
        self.skip(item.display, reason)
        self.items.remove(item)
        self.counts[item.entry] -= 1
        self.total -= item.size

    def copy_into(self, archive: zipfile.ZipFile, top: str, item: Item) -> None:
        info = zipfile.ZipInfo(f"{top}/project/{item.archive}", date_time=zip_time(item.mtime))
        info.create_system = 3 if os.name == "posix" else 0
        info.external_attr = item.mode << 16
        info.file_size = item.size
        info.compress_type = (
            zipfile.ZIP_STORED if item.archive.lower().endswith(STORED_SUFFIXES) else zipfile.ZIP_DEFLATED
        )
        try:
            source = open(item.source, "rb")
        except OSError as exc:
            self.drop(item, f"cannot read: {exc.strerror or exc}")
            return
        with source:
            if item.size <= SMALL_FILE_BYTES:
                try:
                    data = source.read()
                except OSError as exc:
                    self.drop(item, f"cannot read: {exc.strerror or exc}")
                    return
                archive.writestr(info, data)
            else:
                with archive.open(info, "w", force_zip64=item.size >= ZIP64_LIMIT) as target:
                    shutil.copyfileobj(source, target, COPY_CHUNK)

    def write(self, out_path: Path, top: str, manifest_text: str, make_doc: Callable[[], str]) -> None:
        """Copy every collected file into the zip, then add the document."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        partial = out_path.with_name(out_path.name + ".partial")
        now = time.localtime()[:6]
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
                for item in list(self.items):
                    self.copy_into(archive, top, item)
                for name, text in (("HANDOFF.md", make_doc()), ("handoff.json", manifest_text)):
                    info = zipfile.ZipInfo(f"{top}/{name}", date_time=now)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.create_system = 3 if os.name == "posix" else 0
                    info.external_attr = 0o644 << 16
                    archive.writestr(info, text.encode("utf-8"))
            with zipfile.ZipFile(partial) as archive:
                broken = archive.testzip()
                if broken:
                    raise OSError(f"the written zip failed verification at {broken}")
            os.replace(partial, out_path)
        finally:
            if partial.exists():
                partial.unlink()


# --- rendering ----------------------------------------------------------------


def code_span(text: str) -> str:
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def table_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> List[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return lines


def demote_headings(body: str) -> str:
    """Keep the document at exactly eight `##` sections; fenced code is left alone."""
    lines: List[str] = []
    fence: Optional[str] = None
    for line in body.splitlines():
        if fence is None:
            opened = FENCE_OPEN.match(line)
            if opened:
                fence = opened.group(1)
            elif HEADING.match(line):
                line = HEADING.sub("### ", line, count=1)
        else:
            closed = FENCE_CLOSE.match(line)
            if closed and closed.group(1)[0] == fence[0] and len(closed.group(1)) >= len(fence):
                fence = None
        lines.append(line)
    return "\n".join(lines)


def render_doc(
    title: str,
    meta: str,
    sections: Dict[str, str],
    entries: Sequence[dict],
    skipped: Sequence[Tuple[str, str]],
    excluded: Dict[str, List[str]],
) -> str:
    lines = [
        f"# {title}",
        "",
        f"> {meta}",
        "",
        "The eight sections below are the handoff; the project files are under `project/`.",
        "",
    ]
    for key, heading in SECTIONS:
        body = sections.get(key, "")
        lines += [f"## {heading}", "", demote_headings(body) if body else "(none)", ""]

    # The inventory is deliberately not a `##` section: the eight stay the only ones.
    lines += ["---", "", "**Package Contents**", ""]
    if entries:
        rows = [
            (
                code_span(row["source"]),
                code_span(row["archive"]),
                str(row["files"]),
                table_cell(row["note"]),
            )
            for row in entries
        ]
        lines += table(("Source", "In package", "Files", "Note"), rows)
    else:
        lines.append("No project files were packaged.")
    lines.append("")

    if skipped or excluded:
        lines += ["**Not Included**", ""]
        rows = [(code_span(source), table_cell(reason)) for source, reason in skipped]
        for pattern, paths in sorted(excluded.items()):
            shown = code_span(paths[0]) + (f" (+{len(paths) - 1} more)" if len(paths) > 1 else "")
            rows.append((shown, f"excluded by pattern `{pattern}`"))
        lines += table(("Source", "Reason"), rows)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build(args: argparse.Namespace) -> dict:
    manifest_path = Path(os.path.abspath(Path(args.manifest).expanduser()))
    if not manifest_path.is_file():
        raise ManifestError(f"manifest not found: {manifest_path}")
    data, manifest_text = load_manifest(manifest_path)
    reject_unknown(data, TOP_LEVEL_KEYS, "the manifest")
    title = " ".join((opt_str(data, "title") or "Agent Handoff").split())
    agent = opt_str(data, "agent") or ""
    created_at = opt_str(data, "created_at") or ""
    root = resolve_root(data, manifest_path)
    sections = read_checkpoint(data)
    fallback_exclude = opt_patterns(data, "exclude")
    entries = resolve_entries(read_entries(data, fallback_exclude), root)
    max_file = (args.max_file_mb or opt_number(data, "max_file_mb", DEFAULT_MAX_FILE_MB)) * MB
    max_total = (args.max_total_mb or opt_number(data, "max_total_mb", DEFAULT_MAX_TOTAL_MB)) * MB
    allow_secrets = args.allow_secrets or opt_bool(data, "include_secrets", False)
    out_path = resolve_output(args.out, opt_str(data, "output"), manifest_path, title)
    top = out_path.stem or "handoff"

    package = Package(root, manifest_path, out_path, max_file, max_total, allow_secrets)
    sources: List[Tuple[str, str, str]] = []  # per entry: (source, path in package, note)
    for index, entry in enumerate(entries):
        package.counts.append(0)
        label = archive_rel(entry.path, root)
        if label == ".":
            archive = "project/"
        else:
            archive = "project/" + label + ("/" if entry.path.is_dir() else "")
        sources.append((package.display(entry.path), archive, entry.note))
        package.add_entry(entry, index)

    def rows() -> List[dict]:
        return [
            {"source": source, "archive": archive, "files": package.counts[index], "note": note}
            for index, (source, archive, note) in enumerate(sources)
        ]

    def make_doc() -> str:
        meta = [f"Generated {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %z')}"]
        if created_at:
            meta.insert(0, f"Authored {created_at}")
        if agent:
            meta.append(f"Agent: {agent}")
        meta.append(f"{len(package.items)} file(s), {human_size(package.total)}")
        omitted = len(package.skipped) + sum(len(paths) for paths in package.excluded.values())
        if omitted:
            meta.append(f"{omitted} item(s) not included")
        return render_doc(
            title,
            " · ".join(meta),
            sections,
            [row for row in rows() if row["files"]],
            package.skipped,
            package.excluded,
        )

    warnings: List[str] = []
    for key, heading in SECTIONS:
        if key not in sections:
            warnings.append(f'checkpoint section "{heading}" is missing; written as (none)')
    if not args.dry_run:
        package.write(out_path, top, manifest_text, make_doc)
    if not package.items:
        warnings.append("no project files were packaged")

    summary = {
        "ok": True,
        "dry_run": args.dry_run,
        "zip": None,
        "doc": f"{top}/HANDOFF.md",
        "files": len(package.items),
        "bytes": package.total,
        "entries": rows(),
        "skipped": [{"source": source, "reason": reason} for source, reason in package.skipped],
        "excluded": [
            {
                "pattern": pattern,
                "default": pattern in DEFAULT_EXCLUDE,
                "count": len(paths),
                "examples": paths[:3],
            }
            for pattern, paths in sorted(package.excluded.items())
        ],
        "warnings": warnings,
    }
    if not args.dry_run:
        summary["zip"] = str(out_path)
        summary["zip_bytes"] = out_path.stat().st_size
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a handoff zip (HANDOFF.md + project files) from a handoff manifest.",
        epilog=(
            "The manifest is validated strictly: unknown keys, missing paths and bad types stop the build "
            "(exit 2). A JSON summary is printed on stdout."
        ),
    )
    parser.add_argument("manifest", help="path to the handoff manifest JSON")
    parser.add_argument(
        "--out",
        help="zip path (default: the manifest's output, or handoff-<title>-<time>.zip next to the manifest)",
    )
    parser.add_argument("--dry-run", action="store_true", help="validate and report without writing the zip")
    parser.add_argument(
        "--max-file-mb", type=float, help=f"skip files larger than this (default {DEFAULT_MAX_FILE_MB:g})"
    )
    parser.add_argument(
        "--max-total-mb", type=float, help=f"stop adding files at this total (default {DEFAULT_MAX_TOTAL_MB:g})"
    )
    parser.add_argument(
        "--allow-secrets",
        action="store_true",
        help="package files that look like secrets (.env, *.pem, ...)",
    )
    args = parser.parse_args(argv)
    if args.max_file_mb is not None and args.max_file_mb <= 0:
        parser.error("--max-file-mb must be greater than 0")
    if args.max_total_mb is not None and args.max_total_mb <= 0:
        parser.error("--max-total-mb must be greater than 0")
    try:
        summary = build(args)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())