"""Packaging tests for scripts/build_handoff.py (standard library only).

From the repository root:  python -m unittest discover -s tests -v
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_handoff.py"
HEADINGS = [
    "Goal",
    "Constraints & Preferences",
    "Completed Work",
    "Current State",
    "Blockers",
    "Key Decisions",
    "Pending User Asks",
    "Critical Context & Relevant Files",
]

_spec = importlib.util.spec_from_file_location("build_handoff", SCRIPT)
build_handoff = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_handoff)


class Result:
    def __init__(self, code, out, err):
        self.returncode, self.stdout, self.stderr = code, out, err


def run(manifest, *args, cwd=None):
    """Run the script in-process and capture what it prints."""
    out, err = io.StringIO(), io.StringIO()
    previous = os.getcwd()
    if cwd:
        os.chdir(cwd)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = build_handoff.main([str(manifest), *args])
    finally:
        os.chdir(previous)
    return Result(code, out.getvalue(), err.getvalue())


def symlinks_work(where):
    probe = where / "probe-link"
    try:
        os.symlink("target", probe)
    except (OSError, NotImplementedError, AttributeError):
        return False
    probe.unlink()
    return True


def make_project(root, outside, symlinks):
    for folder in ("src/__pycache__", "src/vendor/node_modules", "docs", "empty", "node_modules", "sub", "assets"):
        (root / folder).mkdir(parents=True)
    (root / "src/main.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "src/util.py").write_text("x = 1\n", encoding="utf-8")
    (root / "src/__pycache__/main.cpython-311.pyc").write_bytes(b"\x00\x01")
    (root / "src/vendor/node_modules/inner.js").write_text("inner\n", encoding="utf-8")
    (root / "docs/guide.md").write_text("# Guide\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    (root / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    (root / ".env.example").write_text("TOKEN=\n", encoding="utf-8")
    (root / "node_modules/pkg.js").write_text("x\n", encoding="utf-8")
    (root / "big.bin").write_bytes(b"0" * (2 * 1024 * 1024))
    (root / "sub/note.txt").write_text("note\n", encoding="utf-8")
    (root / "assets/logo.png").write_bytes(bytes(range(256)) * 16)
    outside.mkdir()
    (outside / "note.txt").write_text("outside\n", encoding="utf-8")
    if symlinks:
        # os.path.join: a relative target written with "/" is not a usable link target on Windows.
        os.symlink(os.path.join("src", "main.py"), root / "link.py")
        os.symlink(str(outside / "note.txt"), root / "outside.py")
        os.symlink("docs", root / "docslink")
        os.symlink("missing.txt", root / "broken.py")
        os.symlink(os.path.join("..", "README.md"), root / "sub" / "up.md")


def manifest(files, root=None):
    data = {
        "title": "Demo handoff",
        "agent": "Mavis",
        "created_at": "2026-12-23T18:40:00+08:00",
        "checkpoint": {
            "goal": "Ship the demo.",
            "constraints_and_preferences": ["Python only.", "No new deps."],
            "completed_work": "## Sub heading\nDone the thing.",
            "current_state": "Working tree has the fix.",
            "key_decisions": "Kept it simple.",
            "pending_user_asks": ["Confirm deploy."],
            "critical_context_and_relevant_files": "Run:\n```bash\n## install deps\npytest -q\n```\nTried X, failed.",
        },
        "files": files,
    }
    if root is not None:
        data["project_root"] = str(root)
    return data


def write_manifest(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def zip_names(path):
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        return set(archive.namelist())


class PackagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="agent-bridge-test-"))
        cls.root = cls.tmp / "project"
        cls.work = cls.tmp / "work"
        cls.work.mkdir()
        cls.symlinks = symlinks_work(cls.tmp)
        make_project(cls.root, cls.tmp / "outside", cls.symlinks)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def listed(self):
        entries = [
            "src",
            {"path": "README.md", "note": "entry | with pipe"},
            "docs",
            "empty",
            ".env",
            ".env.example",
            "big.bin",
            "src/main.py",
            "node_modules/pkg.js",
            "sub",
            "assets/logo.png",
        ]
        if self.symlinks:
            entries += ["link.py", "outside.py", "docslink", "broken.py"]
        return entries

    def test_full_package(self):
        mp = write_manifest(self.work / "handoff.json", manifest(self.listed(), self.root))
        out = self.work / "out" / "demo.zip"
        result = run(mp, "--out", str(out), "--max-file-mb", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        with zipfile.ZipFile(out) as archive:
            self.assertIsNone(archive.testzip())
            names = set(archive.namelist())
            doc = archive.read("demo/HANDOFF.md").decode("utf-8")
            raw = archive.read("demo/handoff.json").decode("utf-8")
            by_name = {info.filename: info for info in archive.infolist()}
        for name in (
            "demo/HANDOFF.md",
            "demo/handoff.json",
            "demo/project/src/main.py",
            "demo/project/src/util.py",
            "demo/project/README.md",
            "demo/project/docs/guide.md",
            "demo/project/.env.example",
            "demo/project/node_modules/pkg.js",
            "demo/project/sub/note.txt",
            "demo/project/assets/logo.png",
        ):
            self.assertIn(name, names)
        for name in (
            "demo/project/src/__pycache__/main.cpython-311.pyc",
            "demo/project/src/vendor/node_modules/inner.js",
            "demo/project/.env",
            "demo/project/big.bin",
        ):
            self.assertNotIn(name, names)
        self.assertEqual(sum(1 for n in names if n.endswith("src/main.py")), 1)
        outside_fences = re.sub(r"```.*?```", "", doc, flags=re.S)
        self.assertEqual(re.findall(r"^## (.+)$", outside_fences, re.M), HEADINGS)
        self.assertIsNone(re.search(r"^## Sub heading$", doc, re.M))
        self.assertIn("### Sub heading", doc)
        self.assertIn("## install deps", doc)
        self.assertIn("## Blockers\n\n(none)", doc)
        self.assertEqual(doc.count("(none)"), 1)
        self.assertIn("Authored 2026-12-23T18:40:00+08:00", doc)
        self.assertIn("Agent: Mavis", doc)
        self.assertIn(r"entry \| with pipe", doc)
        self.assertIn("- Python only.\n- No new deps.", doc)
        self.assertEqual(raw, mp.read_text(encoding="utf-8"))
        reasons = {item["source"]: item["reason"] for item in summary["skipped"]}
        for source, needle in (
            (".env", "secret"),
            ("big.bin", "larger than"),
            ("empty", "empty folder"),
            ("src/main.py", "already packaged"),
        ):
            self.assertIn(needle, reasons.get(source, ""), source)
        patterns = {item["pattern"]: item for item in summary["excluded"]}
        self.assertTrue(patterns["__pycache__"]["default"])
        self.assertTrue(any("Blockers" in warning for warning in summary["warnings"]))
        counts = {item["source"]: item["files"] for item in summary["entries"]}
        self.assertEqual(counts["src"], 2)
        self.assertEqual(counts["docs"], 1)
        self.assertEqual(counts["sub"], 2 if self.symlinks else 1, reasons)
        self.assertEqual(summary["files"], 10 if self.symlinks else 8)
        self.assertEqual(summary["zip"], str(out))
        self.assertEqual(by_name["demo/project/assets/logo.png"].compress_type, zipfile.ZIP_STORED)
        self.assertEqual(by_name["demo/project/src/main.py"].compress_type, zipfile.ZIP_DEFLATED)
        if self.symlinks:
            for name in ("demo/project/link.py", "demo/project/sub/up.md"):
                self.assertIn(name, names, reasons)
            for name in ("demo/project/outside.py", "demo/project/broken.py"):
                self.assertNotIn(name, names, reasons)
            self.assertFalse(any("docslink" in n for n in names), reasons)
            self.assertIn("outside", reasons.get("outside.py", ""))
            self.assertIn("broken symlink", reasons.get("broken.py", ""))
            self.assertIn("symlinked folder", reasons.get("docslink", ""))

    def test_manifest_errors_stop_the_build(self):
        base = manifest(self.listed(), self.root)

        def attempt(mutate):
            data = json.loads(json.dumps(base))
            mutate(data)
            return run(write_manifest(self.work / "m.json", data), "--dry-run")

        result = attempt(lambda d: d.update(file=d["files"]))
        self.assertEqual((result.returncode, "unknown key" in result.stderr), (2, True))
        result = attempt(lambda d: d["checkpoint"].update(next_steps="x"))
        self.assertEqual((result.returncode, "unknown checkpoint section" in result.stderr), (2, True))
        result = attempt(lambda d: d["files"].extend(["nope/a.txt", "nope/b.txt"]))
        self.assertEqual(result.returncode, 2)
        self.assertIn("nope/a.txt", result.stderr)
        self.assertIn("nope/b.txt", result.stderr)
        result = attempt(lambda d: d["checkpoint"].update(goal=5))
        self.assertEqual((result.returncode, "must be a string" in result.stderr), (2, True))
        result = attempt(lambda d: d.pop("files"))
        self.assertEqual((result.returncode, '"files" is required' in result.stderr), (2, True))
        result = attempt(lambda d: d.pop("checkpoint"))
        self.assertEqual((result.returncode, '"checkpoint" is required' in result.stderr), (2, True))
        result = attempt(lambda d: d["files"].append({"path": "README.md", "size": 1}))
        self.assertEqual((result.returncode, "unknown key" in result.stderr), (2, True))
        result = attempt(lambda d: d.update(max_total_mb=0))
        self.assertEqual((result.returncode, "greater than 0" in result.stderr), (2, True))
        bad = self.work / "bad.json"
        bad.write_text('{"title": "x",}', encoding="utf-8")
        result = run(bad, "--dry-run")
        self.assertEqual((result.returncode, "line" in result.stderr), (2, True))
        result = run(self.work / "absent.json", "--dry-run")
        self.assertEqual((result.returncode, "not found" in result.stderr), (2, True))

    def test_heading_labels_and_dry_run(self):
        data = manifest(["."], self.root)
        data["checkpoint"] = {heading: "content of " + heading for heading in HEADINGS}
        mp = write_manifest(self.work / "labels.json", data)
        result = run(mp, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["warnings"], [])
        self.assertIsNone(summary["zip"])
        self.assertTrue(summary["dry_run"])
        self.assertEqual(sorted(p.name for p in self.work.glob("*.zip")), [])

    def test_options(self):
        data = manifest(["."], self.root)
        data["checkpoint"] = {heading: "content of " + heading for heading in HEADINGS}
        mp = write_manifest(self.work / "m.json", data)

        result = run(mp, "--allow-secrets", "--out", str(self.work / "a.zip"))
        self.assertEqual(result.returncode, 0, result.stderr)
        names = zip_names(self.work / "a.zip")
        self.assertIn("a/project/.env", names)
        self.assertIn("a/project/src/main.py", names)
        self.assertNotIn("a/project/node_modules/pkg.js", names)
        self.assertNotIn("a/project/src/vendor/node_modules/inner.js", names)

        data["files"] = ["node_modules"]
        mp = write_manifest(self.work / "m1b.json", data)
        run(mp, "--out", str(self.work / "a2.zip"))
        self.assertIn("a2/project/node_modules/pkg.js", zip_names(self.work / "a2.zip"))

        data["files"] = [{"path": "src", "exclude": []}, "docs"]
        mp = write_manifest(self.work / "m2.json", data)
        run(mp, "--out", str(self.work / "b.zip"))
        self.assertIn("b/project/src/vendor/node_modules/inner.js", zip_names(self.work / "b.zip"))

        data["files"] = ["."]
        data["exclude"] = ["docs"]
        data["output"] = "rel/out.zip"
        mp = write_manifest(self.work / "m3.json", data)
        result = run(mp)
        summary = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(summary["zip"], str(self.work / "rel" / "out.zip"))
        self.assertTrue(any(e["pattern"] == "docs" and not e["default"] for e in summary["excluded"]))
        self.assertNotIn("rel/out.zip/project/docs/guide.md", zip_names(self.work / "rel" / "out.zip"))

        data.pop("exclude")
        data.pop("output")
        mp = write_manifest(self.work / "m4.json", data)
        previous = os.getcwd()
        os.chdir(self.work)
        try:
            expected = os.path.join(os.getcwd(), "rel.zip")  # the script reports the cwd as the OS gives it
        finally:
            os.chdir(previous)
        result = run(mp, "--out", "rel.zip", cwd=str(self.work))
        self.assertEqual(json.loads(result.stdout)["zip"], expected)
        result = run(mp, "--out", str(self.work / "noext"), "--max-total-mb", "0.000001")
        summary = json.loads(result.stdout)
        self.assertTrue(summary["zip"].endswith("noext.zip"))
        self.assertEqual(summary["files"], 0)
        reasons = {item["source"]: item["reason"] for item in summary["skipped"]}
        self.assertIn("would exceed", reasons.get("README.md", ""))
        self.assertIn("would exceed", reasons.get("src/main.py", ""))
        result = run(mp)
        zipped = Path(json.loads(result.stdout)["zip"])
        self.assertEqual(zipped.parent, self.work)
        self.assertIsNotNone(re.match(r"handoff-demo-handoff-\d{8}-\d{4}\.zip", zipped.name))

        elsewhere = self.tmp / "elsewhere" / "note.txt"
        elsewhere.parent.mkdir(parents=True, exist_ok=True)
        elsewhere.write_text("elsewhere\n", encoding="utf-8")
        data["files"] = [str(elsewhere)]
        mp = write_manifest(self.work / "m5.json", data)
        result = run(mp, "--out", str(self.work / "c.zip"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(n.endswith("elsewhere/note.txt") for n in zip_names(self.work / "c.zip")))

        data = manifest(["README.md"])
        data["project_root"] = "../project"
        mp = write_manifest(self.work / "m6.json", data)
        result = run(mp, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["files"], 1)

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "needs an unprivileged POSIX user")
    def test_unreadable_file_is_left_out(self):
        locked = self.root / "sub" / "locked.txt"
        locked.write_text("locked\n", encoding="utf-8")
        os.chmod(locked, 0)
        try:
            mp = write_manifest(self.work / "locked.json", manifest(["sub"], self.root))
            result = run(mp, "--out", str(self.work / "locked.zip"))
        finally:
            os.chmod(locked, stat.S_IRUSR | stat.S_IWUSR)
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        names = zip_names(self.work / "locked.zip")
        self.assertNotIn("locked/project/sub/locked.txt", names)
        self.assertIn("locked/project/sub/note.txt", names)
        reasons = {item["source"]: item["reason"] for item in summary["skipped"]}
        self.assertIn("cannot read", reasons.get("sub/locked.txt", ""))
        expected = 2 if self.symlinks else 1
        self.assertEqual(next(e["files"] for e in summary["entries"] if e["source"] == "sub"), expected)
        with zipfile.ZipFile(self.work / "locked.zip") as archive:
            doc = archive.read("locked/HANDOFF.md").decode("utf-8")
        self.assertIn("`sub/locked.txt`", doc)


if __name__ == "__main__":
    unittest.main()