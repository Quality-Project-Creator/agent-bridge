#!/usr/bin/env python3
"""Build an agent handoff package from a manifest.

    python3 build_handoff.py MANIFEST [--out ZIP] [--dry-run]

The manifest is one JSON object written by the agent: an eight-section
checkpoint (the MiniMax Code Checkpoint format) plus the project files and
folders that belong in the package. This script turns it into one zip:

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
from pathlib import Path, PurePosixPath
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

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

DEFAULT_MAX_FILE_MB = 50.0
DEFAULT_MAX_TOTAL_MB = 200.0
MB = 1024 * 1024
COPY_CHUNK = 1024 * 1024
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


def match_pattern(patterns: Sequence[str], name: str, rel: str) -> Optional[str]:
    for pattern in patterns:
        if fnmatch.fnmatchcase(name, pattern):
            return pattern
        if "/" in pattern and fnmatch.fnmatchcase(rel, pattern):
            return pattern
    return None


def is_secret(name: str) -> bool:
    if any(fnmatch.fnmatchcase(name, ok) for ok in SECRET_EXCEPTIONS):
        return False
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in SECRET_PATTERNS)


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


# --- collecting files --------------------------------------------------------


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
        self.manifest_path = manifest_path
        self.out_path = out_path
        self.max_file = max_file
        self.max_total = max_total
        self.allow_secrets = allow_secrets
        self.items: List[Tuple[str, Path]] = []  # (path inside the package, source)
        self.owners: Dict[str, str] = {}
        self.folders: Set[str] = set()
        self.skipped: List[Tuple[str, str]] = []  # (source, reason)
        self.excluded: Dict[str, List[str]] = {}  # pattern -> sources
        self.total = 0

    def display(self, path: Path) -> str:
        if is_inside(path, self.root):
            return path.relative_to(self.root).as_posix()
        return path.as_posix()

    def skip(self, path: Path, reason: str) -> None:
        self.skipped.append((self.display(path), reason))

    def exclude(self, pattern: str, path: Path) -> None:
        self.excluded.setdefault(pattern, []).append(self.display(path))

    def reserve(self, archive: str, source: Path) -> Optional[str]:
        if archive in self.owners:
            return f"already packaged from {self.owners[archive]}"
        if archive in self.folders:
            return "a folder with this path is already in the package"
        parents = [parent.as_posix() for parent in PurePosixPath(archive).parents]
        for parent in parents:
            if parent in self.owners:
                return f"conflicts with the file packaged from {self.owners[parent]}"
        self.owners[archive] = self.display(source)
        self.folders.update(parents)
        return None

    def add_file(self, source: Path, archive: str) -> bool:
        # The manifest ships as handoff.json; the zip cannot contain itself.
        if source == self.manifest_path or source == self.out_path:
            return False
        if not self.allow_secrets and is_secret(source.name):
            self.skip(source, "looks like a secret (use --allow-secrets or include_secrets to package it)")
            return False
        try:
            info = os.stat(source)
            if not stat.S_ISREG(info.st_mode):
                self.skip(source, "not a regular file")
                return False
            if info.st_size > self.max_file:
                self.skip(source, f"larger than max_file_mb ({human_size(self.max_file)})")
                return False
            if self.total + info.st_size > self.max_total:
                self.skip(source, f"would exceed max_total_mb ({human_size(self.max_total)})")
                return False
            with open(source, "rb"):
                pass
        except OSError as exc:
            self.skip(source, f"cannot read: {exc.strerror or exc}")
            return False
        conflict = self.reserve(archive, source)
        if conflict:
            self.skip(source, conflict)
            return False
        self.items.append((archive, source))
        self.total += info.st_size
        return True

    def add_path(self, path: Path, archive: str) -> bool:
        if os.path.islink(path):
            target = Path(os.path.realpath(path))
            if not target.exists():
                self.skip(path, "broken symlink")
                return False
            if not is_inside(target, self.root_real):
                self.skip(path, "symlink target is outside project_root")
                return False
        return self.add_file(path, archive)

    def add_entry(self, entry: Entry) -> int:
        """Add one listed file or folder; return how many files were packaged."""
        path = entry.path
        assert path is not None
        patterns = DEFAULT_EXCLUDE if entry.exclude is None else entry.exclude
        if os.path.islink(path) and path.is_dir():
            self.skip(path, "symlinked folder is not followed")
            return 0
        base = archive_rel(path, self.root)
        if not path.is_dir():
            return int(self.add_path(path, base))
        before = len(self.items)

        def on_error(exc: OSError) -> None:
            if exc.filename:
                self.skip(Path(exc.filename), f"cannot read folder: {exc.strerror or exc}")

        for dirpath, dirnames, filenames in os.walk(path, onerror=on_error):
            here = Path(dirpath)
            if not dirnames and not filenames:
                self.skip(here, "empty folder")
                continue
            kept: List[str] = []
            for name in dirnames:
                full = here / name
                pattern = match_pattern(patterns, name, full.relative_to(path).as_posix())
                if pattern:
                    self.exclude(pattern, full)
                elif os.path.islink(full):
                    self.skip(full, "symlinked folder is not followed")
                else:
                    kept.append(name)
            dirnames[:] = kept
            for name in sorted(filenames):
                full = here / name
                rel = full.relative_to(path).as_posix()
                pattern = match_pattern(patterns, name, rel)
                if pattern:
                    self.exclude(pattern, full)
                    continue
                archive = rel if base in ("", ".") else f"{base}/{rel}"
                self.add_path(full, archive)
        return len(self.items) - before


# --- rendering and writing ---------------------------------------------------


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


def write_zip(out_path: Path, top: str, items: Sequence[Tuple[str, Path]], doc: str, manifest_text: str) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    partial = out_path.with_name(out_path.name + ".partial")
    now = time.localtime()[:6]
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in (("HANDOFF.md", doc), ("handoff.json", manifest_text)):
                info = zipfile.ZipInfo(f"{top}/{name}", date_time=now)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3 if os.name == "posix" else 0
                info.external_attr = 0o644 << 16
                archive.writestr(info, text.encode("utf-8"))
            for arcname, source in items:
                info_stat = os.stat(source)
                info = zipfile.ZipInfo(f"{top}/project/{arcname}", date_time=zip_time(info_stat.st_mtime))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3 if os.name == "posix" else 0
                info.external_attr = (stat.S_IMODE(info_stat.st_mode) & 0xFFFF) << 16
                info.file_size = info_stat.st_size
                with open(source, "rb") as src, archive.open(
                    info, "w", force_zip64=info_stat.st_size >= ZIP64_LIMIT
                ) as dst:
                    shutil.copyfileobj(src, dst, COPY_CHUNK)
        with zipfile.ZipFile(partial) as archive:
            broken = archive.testzip()
            if broken:
                raise OSError(f"the written zip failed verification at {broken}")
        os.replace(partial, out_path)
    finally:
        if partial.exists():
            partial.unlink()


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
    rows: List[dict] = []
    for entry in entries:
        count = package.add_entry(entry)
        label = archive_rel(entry.path, root)
        if label == ".":
            archive = "project/"
        else:
            archive = "project/" + label + ("/" if entry.path.is_dir() else "")
        rows.append(
            {
                "source": package.display(entry.path),
                "archive": archive,
                "files": count,
                "note": entry.note,
            }
        )

    meta = [f"Generated {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %z')}"]
    if created_at:
        meta.insert(0, f"Authored {created_at}")
    if agent:
        meta.append(f"Agent: {agent}")
    meta.append(f"{len(package.items)} file(s), {human_size(package.total)}")
    omitted = len(package.skipped) + sum(len(paths) for paths in package.excluded.values())
    if omitted:
        meta.append(f"{omitted} item(s) not included")

    warnings: List[str] = []
    for key, heading in SECTIONS:
        if key not in sections:
            warnings.append(f'checkpoint section "{heading}" is missing; written as (none)')
    if not package.items:
        warnings.append("no project files were packaged")

    doc = render_doc(
        title,
        " · ".join(meta),
        sections,
        [row for row in rows if row["files"]],
        package.skipped,
        package.excluded,
    )

    summary = {
        "ok": True,
        "dry_run": args.dry_run,
        "zip": None,
        "doc": f"{top}/HANDOFF.md",
        "files": len(package.items),
        "bytes": package.total,
        "entries": rows,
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
        write_zip(out_path, top, package.items, doc, manifest_text)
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
