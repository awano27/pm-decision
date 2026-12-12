"""Exercise the Kev one-day launcher offline, with isolated PowerShell processes.

Network, task scheduling, and production Python invocations are blocked or replaced
by fixtures. The archive, path-selection, and runtime-import checks use real files.
"""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "start-kimeru-day.ps1"
LAUNCHER = ROOT / "run-kimeru-today.cmd"
POWERSHELL = shutil.which("powershell")
WINDOWS_ONLY = unittest.skipUnless(
    sys.platform == "win32" and POWERSHELL,
    "Windows PowerShell 5.1 is needed for the one-day launcher",
)
COMMIT = "1" * 40
TEST_KEY = "synthetic-launcher-key-not-a-credential"
KEV_URL = "http://127.0.0.1:18999/v1"
RESULT_PREFIX = "KIMERU_TEST_RESULT="
KEEP_ENV = {
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE",
    "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "PROGRAMFILES",
}


def ps_string(value):
    return "'" + str(value).replace("'", "''") + "'"


def write_source(path):
    """A minimal local source tree; it cannot call a model or open Teams."""
    for name, contents in {
        "README.md": "fixture",
        "pyproject.toml": '[project]\nname = "fixture"\nversion = "0"\n',
        "kimeru/__init__.py": "",
        "kimeru/__main__.py": "raise SystemExit(0)\n",
        "kimeru/cli.py": "",
        "kimeru/ai_suitability.py": "def requires_assessment(result, backend):\n    return True\n",
        "graphs/teams_chat.json": "{}",
        "playbooks/reply.json": "{}",
    }.items():
        dest = path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(contents, encoding="utf-8")


@WINDOWS_ONLY
class PowerShellFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="kimeru-day-test-")
        self.addCleanup(self.temp.cleanup)
        # Hosted Windows TMP may use RUNNER~1, while Python's module probe resolves long paths.
        self.base = Path(self.temp.name).resolve()
        self.source = self.base / "old source's folder"
        self.state = self.base / "state"
        self.out = self.base / "production records"
        self.inbox = self.base / "incoming"
        self.stage = self.base / "staged source"
        for p in (self.source, self.state, self.out, self.inbox):
            p.mkdir()
        write_source(self.source)
        self.launcher_root = self.base / "launcher folder"
        (self.launcher_root / "tools").mkdir(parents=True)
        self.script = self.launcher_root / "tools" / SCRIPT.name
        shutil.copy2(SCRIPT, self.script)

    def environment(self, *, key=False):
        env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV}
        for name, directory in (
            ("USERPROFILE", "profile"), ("APPDATA", "appdata"),
            ("LOCALAPPDATA", "localappdata"), ("TEMP", "temp"), ("TMP", "temp"),
        ):
            path = self.base / directory
            path.mkdir(exist_ok=True)
            env[name] = str(path)
        env.update({
            "KIMERU_STATE_DIR": str(self.state), "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1",
            "PSModulePath": str(Path(POWERSHELL).parent / "Modules"),
        })
        if key:
            env["TYPESAFE_API_KEY"] = TEST_KEY
        return env

    def run_ps(self, body, *, config=None, key=False, timeout=30):
        config = dict(config or {})
        config.update({
            "source": str(self.source), "state": str(self.state),
            "out": str(self.out), "inbox": str(self.inbox), "stage": str(self.stage),
            "commit": COMMIT, "python": sys.executable,
        })
        encoded = base64.b64encode(json.dumps(config).encode("utf-8")).decode("ascii")
        harness = self.base / "harness.ps1"
        harness.write_text(
            # Windows PowerShell can prepend machine-wide modules during startup.
            # Limit discovery before the first cmdlet, even with a fresh profile per test.
            '$env:PSModulePath = "$PSHOME\\Modules"\n'
            "$ErrorActionPreference = 'Stop'\n"
            "$ProgressPreference = 'SilentlyContinue'\n"
            "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)\n"
            "$cfg = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"
            + encoded + "')) | ConvertFrom-Json\n"
            "function Invoke-RestMethod { throw 'UNMOCKED_NETWORK' }\n"
            "function Invoke-WebRequest { throw 'UNMOCKED_NETWORK' }\n"
            "function Get-ScheduledTask { throw 'UNMOCKED_TASK_READ' }\n"
            "function Disable-ScheduledTask { throw 'UNMOCKED_TASK_MUTATION' }\n"
            "function Enable-ScheduledTask { throw 'UNMOCKED_TASK_MUTATION' }\n"
            "function Set-ScheduledTask { throw 'UNMOCKED_TASK_MUTATION' }\n"
            "function Register-ScheduledTask { throw 'UNMOCKED_TASK_MUTATION' }\n"
            "function Unregister-ScheduledTask { throw 'UNMOCKED_TASK_MUTATION' }\n"
            "function Start-Process { throw 'UNMOCKED_PROCESS' }\n"
            "function Import-Module { throw 'UNMOCKED_MODULE_IMPORT' }\n"
            ". " + ps_string(self.script) + "\n"
            "function Emit-TestResult($value) {\n"
            "    Write-Output ('" + RESULT_PREFIX + "' + ($value | ConvertTo-Json -Depth 20 -Compress))\n"
            "}\n" + body,
            encoding="utf-8-sig",
        )
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(harness)],
            cwd=self.base, env=self.environment(key=key), input="", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(TEST_KEY, result.stdout + result.stderr)
        self.last_console_output = "\n".join(
            line for line in result.stdout.splitlines() if not line.startswith(RESULT_PREFIX)
        ) + result.stderr
        rows = [line[len(RESULT_PREFIX):] for line in result.stdout.splitlines()
                if line.startswith(RESULT_PREFIX)]
        self.assertEqual(len(rows), 1, result.stdout + result.stderr)
        return json.loads(rows[0])

    def make_archive(self, *, extra=None, name="release.zip"):
        write_source(self.stage)
        archive = self.base / name
        prefix = f"pm-decision-{COMMIT}/"
        with zipfile.ZipFile(archive, "w") as zipped:
            for path in self.stage.rglob("*"):
                if path.is_file():
                    zipped.write(path, prefix + path.relative_to(self.stage).as_posix())
            if extra:
                entry, contents = extra
                zipped.writestr(entry, contents)
        return archive

    def make_bundle(self, destination):
        write_source(self.stage)
        archive = destination / "kimeru-update.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            for path in self.stage.rglob("*"):
                if path.is_file():
                    zipped.write(path, "kimeru-source/" + path.relative_to(self.stage).as_posix())
        manifest = {"schema_version": 1, "archive": archive.name,
                    "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                    "root": "kimeru-source", "label": "synthetic bundled source"}
        (destination / "kimeru-update.json").write_text(json.dumps(manifest), encoding="utf-8")
        return archive, manifest


class TestLauncherFiles(unittest.TestCase):
    def test_launcher_encoding_and_powershell_encoding(self):
        LAUNCHER.read_bytes().decode("ascii")
        self.assertTrue(SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf"),
                        "PowerShell 5.1 must read the Japanese messages correctly")


class TestPaths(PowerShellFixture):
    def paths(self, params=""):
        return self.run_ps(
            "try {\n"
            "    $p = Resolve-KimeruDataPaths -SourceRoot $cfg.source -StateDir $cfg.state "
            + params + "\n"
            "    Emit-TestResult @{ok=$true;paths=$p}\n"
            "} catch { Emit-TestResult @{ok=$false;message=$_.Exception.Message} }\n"
        )

    def test_explicit_paths_preserve_the_existing_records(self):
        record = self.out / "decisions.jsonl"
        record.write_bytes(b'{"id":"existing"}\n')
        before = record.read_bytes()
        result = self.paths("-Out $cfg.out -Inbox $cfg.inbox")
        self.assertTrue(result["ok"], result)
        for name, expected in (("SourceRoot", self.source), ("StateDir", self.state),
                               ("Out", self.out), ("Inbox", self.inbox)):
            self.assertEqual(Path(result["paths"][name]), expected)
        self.assertEqual(record.read_bytes(), before)

    def test_empty_install_uses_the_managed_data_directory(self):
        result = self.paths()
        self.assertTrue(result["ok"], result)
        self.assertEqual(Path(result["paths"]["Out"]), self.state)
        self.assertEqual(Path(result["paths"]["Inbox"]), self.state / "inbox")

    def test_existing_manual_records_are_found(self):
        manual = self.source / "out"
        manual.mkdir()
        (manual / "decisions.jsonl").write_text('{"existing":true}\n', encoding="utf-8")
        result = self.paths()
        self.assertTrue(result["ok"], result)
        self.assertEqual(Path(result["paths"]["Out"]), manual)

    def test_two_record_locations_require_an_explicit_out(self):
        manual = self.source / "out"
        manual.mkdir()
        for target in (manual, self.state):
            (target / "decisions.jsonl").write_text('{"existing":true}\n', encoding="utf-8")
        result = self.paths()
        self.assertFalse(result["ok"], result)
        self.assertIn("-Out", result["message"])
        explicit = self.paths("-Out $cfg.out -Inbox $cfg.inbox")
        self.assertTrue(explicit["ok"], explicit)

    def test_competing_inboxes_require_an_explicit_inbox(self):
        for target in (self.source / "inbox", self.state / "inbox"):
            target.mkdir()
            (target / "incoming.json").write_text('{"existing":true}', encoding="utf-8")
        result = self.paths()
        self.assertFalse(result["ok"], result)
        self.assertIn("-Inbox", result["message"])
        explicit = self.paths("-Inbox $cfg.inbox")
        self.assertTrue(explicit["ok"], explicit)


class TestArchives(PowerShellFixture):
    def expand(self, archive, destination):
        return self.run_ps(
            "try {\n"
            "    $p = Expand-KimeruArchive -Archive $cfg.archive -Destination $cfg.destination -Commit $cfg.commit\n"
            "    Emit-TestResult @{ok=$true;root=$p}\n"
            "} catch { Emit-TestResult @{ok=$false;message=$_.Exception.Message} }\n",
            config={"archive": str(archive), "destination": str(destination)},
        )

    def test_valid_pinned_archive_extracts_beside_the_old_source(self):
        old = self.source / "README.md"
        old.write_text("user-owned old source", encoding="utf-8")
        archive = self.make_archive()
        result = self.expand(archive, self.base / "expanded")
        self.assertTrue(result["ok"], result)
        staged = Path(result["root"])
        self.assertTrue((staged / "kimeru" / "ai_suitability.py").is_file())
        self.assertEqual(old.read_text(encoding="utf-8"), "user-owned old source")

    def test_rejects_paths_that_can_escape_the_release(self):
        entries = ["../escape.txt", "/escape.txt", "C:/escape.txt",
                   f"pm-decision-{COMMIT}/../../escape.txt", "..\\escape.txt"]
        for index, entry in enumerate(entries):
            with self.subTest(entry=entry):
                archive = self.make_archive(extra=(entry, "must not escape"), name=f"bad-{index}.zip")
                result = self.expand(archive, self.base / f"expanded-{index}")
                self.assertFalse(result["ok"], result)
                self.assertFalse((self.base / "escape.txt").exists())

    def test_rejects_unix_symlink_entries(self):
        entry = zipfile.ZipInfo(f"pm-decision-{COMMIT}/linked")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive = self.make_archive(extra=(entry, "../../escape.txt"))
        result = self.expand(archive, self.base / "expanded")
        self.assertFalse(result["ok"], result)
        self.assertFalse((self.base / "escape.txt").exists())

    def test_wrong_commit_root_is_rejected(self):
        archive = self.base / "wrong.zip"
        write_source(self.stage)
        with zipfile.ZipFile(archive, "w") as zipped:
            for path in self.stage.rglob("*"):
                if path.is_file():
                    zipped.write(path, "pm-decision-" + "2" * 40 + "/" + path.relative_to(self.stage).as_posix())
        self.assertFalse(self.expand(archive, self.base / "expanded")["ok"])


class TestBundledUpdate(PowerShellFixture):
    def bundle(self):
        return self.make_bundle(self.source)

    def stage_update(self):
        staging = self.base / "update staging"
        staging.mkdir(exist_ok=True)
        return self.run_ps(
            "$script:remoteCalls = 0\n"
            "function Get-KimeruMainCommit { $script:remoteCalls++; throw 'must not fetch remote main' }\n"
            "function Save-KimeruArchive { $script:remoteCalls++; throw 'must not download a remote archive' }\n"
            "try { $update = Stage-KimeruUpdate -SourceRoot $cfg.source -StageDirectory $cfg.staging; "
            "Emit-TestResult @{ok=$true;update=$update;remote_calls=$script:remoteCalls} }\n"
            "catch { Emit-TestResult @{ok=$false;remote_calls=$script:remoteCalls} }\n",
            config={"staging": str(staging)},
        )

    def test_verified_bundled_source_is_used_without_fetching_older_main(self):
        archive, manifest = self.bundle()
        before = archive.read_bytes()
        result = self.stage_update()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["remote_calls"], 0)
        self.assertTrue((Path(result["update"]["Root"]) / "kimeru" / "ai_suitability.py").is_file())
        self.assertIn(manifest["label"], result["update"]["Label"])
        self.assertEqual(archive.read_bytes(), before)

    def test_bundle_verification_does_not_require_get_filehash_or_a_module_path(self):
        self.bundle()
        staging = self.base / "update staging"
        staging.mkdir()
        modules = self.base / "empty PowerShell modules"
        modules.mkdir()
        result = self.run_ps(
            "$script:remoteCalls = 0\n"
            "function Get-KimeruMainCommit { $script:remoteCalls++; throw 'must not fetch remote main' }\n"
            "function Save-KimeruArchive { $script:remoteCalls++; throw 'must not download a remote archive' }\n"
            "Get-Command Remove-Item | Out-Null\n"
            "$env:PSModulePath = $cfg.empty_modules\n"
            # The harness's JSON decoder already imported Utility's exported functions.
            "Remove-Item -LiteralPath Function:\\Get-FileHash -ErrorAction SilentlyContinue\n"
            "$PSModuleAutoLoadingPreference = 'None'\n"
            "$hashCommandAvailable = [bool](Get-Command Get-FileHash -ErrorAction SilentlyContinue)\n"
            "try { $update = Stage-KimeruUpdate -SourceRoot $cfg.source -StageDirectory $cfg.staging; "
            "Emit-TestResult @{ok=$true;update=$update;hash_command_available=$hashCommandAvailable;remote_calls=$script:remoteCalls} }\n"
            "catch { Emit-TestResult @{ok=$false;hash_command_available=$hashCommandAvailable;remote_calls=$script:remoteCalls} }\n",
            config={"staging": str(staging), "empty_modules": str(modules)},
        )
        self.assertFalse(result["hash_command_available"], result)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["update"]["Bundled"])
        self.assertEqual(result["remote_calls"], 0)
        self.assertTrue((Path(result["update"]["Root"]) / "kimeru" / "ai_suitability.py").is_file())

    def test_corrupt_bundle_never_falls_back_to_remote_main(self):
        archive, _ = self.bundle()
        with archive.open("ab") as stream:
            stream.write(b"changed after hashing")
        result = self.stage_update()
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["remote_calls"], 0)

    def test_invalid_manifest_never_falls_back_to_remote_main(self):
        _, manifest = self.bundle()
        for variant in ("not JSON", json.dumps({**manifest, "archive": "../outside.zip"}),
                        json.dumps({**manifest, "schema_version": 2}),
                        json.dumps({**manifest, "root": "../other-source"}),
                        json.dumps({**manifest, "sha256": "0" * 63}),
                        json.dumps({**manifest, "label": "unsafe\nlabel"})):
            with self.subTest(manifest=variant):
                (self.source / "kimeru-update.json").write_text(variant, encoding="utf-8")
                result = self.stage_update()
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["remote_calls"], 0)

    def test_a_missing_bundle_member_never_falls_back_to_remote_main(self):
        for missing in ("kimeru-update.json", "kimeru-update.zip"):
            with self.subTest(missing=missing):
                self.bundle()
                (self.source / missing).unlink()
                result = self.stage_update()
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["remote_calls"], 0)

    def test_absent_bundle_uses_the_pinned_remote_archive(self):
        archive = self.make_archive()
        staging = self.base / "update staging"
        staging.mkdir()
        result = self.run_ps(
            "$script:remoteCalls = @()\n"
            "function Get-KimeruMainCommit { $script:remoteCalls += 'commit'; return $cfg.commit }\n"
            "function Save-KimeruArchive($Commit, $Destination) {\n"
            "    $script:remoteCalls += $Commit\n"
            "    Copy-Item -LiteralPath $cfg.archive -Destination $Destination\n"
            "}\n"
            "$update = Stage-KimeruUpdate -SourceRoot $cfg.source -StageDirectory $cfg.staging\n"
            "Emit-TestResult @{update=$update;remote_calls=$script:remoteCalls}\n",
            config={"archive": str(archive), "staging": str(staging)},
        )
        self.assertEqual(result["remote_calls"], ["commit", COMMIT])
        self.assertFalse(result["update"]["Bundled"])
        self.assertEqual(result["update"]["Commit"], COMMIT)
        self.assertTrue((Path(result["update"]["Root"]) / "kimeru" / "ai_suitability.py").is_file())


class TestLauncherProcess(PowerShellFixture):
    def test_cmd_forwards_arguments_and_python_script_exit_code(self):
        wrapper = self.base / "cmd launcher folder"
        (wrapper / "tools").mkdir(parents=True)
        shutil.copy2(LAUNCHER, wrapper / LAUNCHER.name)
        result_file = wrapper / "received.json"
        (wrapper / "tools" / SCRIPT.name).write_text(
            "param([double]$Hours, [switch]$DisableExistingTasks)\n"
            "@{hours=$Hours;disable=[bool]$DisableExistingTasks} | ConvertTo-Json | "
            "Set-Content -Encoding UTF8 -LiteralPath " + ps_string(result_file) + "\nexit 37\n",
            encoding="utf-8-sig",
        )
        result = subprocess.run(
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(wrapper / LAUNCHER.name),
             "-Hours", "1", "-DisableExistingTasks"],
            cwd=self.base, env=self.environment(), input="", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=20,
        )
        self.assertEqual(result.returncode, 37, result.stdout + result.stderr)
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8-sig")),
                         {"hours": 1, "disable": True})

    def test_legacy_jev_entrypoints_forward_to_the_kev_launcher(self):
        for entry in ("run-jev-today.cmd", "tools/start-jev-day.ps1"):
            with self.subTest(entry=entry):
                wrapper = self.base / ("legacy " + Path(entry).stem)
                (wrapper / "tools").mkdir(parents=True)
                shutil.copy2(ROOT / entry, wrapper / entry)
                result_file = wrapper / "received.json"
                (wrapper / "tools" / SCRIPT.name).write_text(
                    "param([double]$Hours, [switch]$DisableExistingTasks, [string]$KevModel)\n"
                    "@{hours=$Hours;disable=[bool]$DisableExistingTasks;model=$KevModel} | ConvertTo-Json | "
                    "Set-Content -Encoding UTF8 -LiteralPath " + ps_string(result_file) + "\nexit 37\n",
                    encoding="utf-8-sig",
                )
                shutil.copy2(LAUNCHER, wrapper / LAUNCHER.name)
                command = ([os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(wrapper / entry)]
                           if entry.endswith(".cmd") else
                           [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wrapper / entry)])
                result = subprocess.run(
                    command + ["-Hours", "1", "-DisableExistingTasks", "-KevModel", "kev-0.8b"],
                    cwd=self.base, env=self.environment(), input="", capture_output=True,
                    text=True, encoding="utf-8", errors="replace", timeout=20,
                )
                self.assertEqual(result.returncode, 37, result.stdout + result.stderr)
                self.assertEqual(json.loads(result_file.read_text(encoding="utf-8-sig")),
                                 {"hours": 1, "disable": True, "model": "kev-0.8b"})


class TestRuntimeChecks(PowerShellFixture):
    def test_real_python_selection_and_import_use_the_staged_source(self):
        write_source(self.stage)
        result = self.run_ps(
            "$python = Select-KimeruPython -SourceRoot $cfg.source -StageRoot $cfg.stage\n"
            "Test-KimeruRuntime -Python $python -StageRoot $cfg.stage\n"
            "$probe = Invoke-KimeruPython -Python $python -WorkingDirectory $cfg.stage -Capture "
            "-Arguments @('-B', '-c', 'print(42)')\n"
            "Emit-TestResult @{python=$python;probe=$probe}\n"
        )
        self.assertTrue(Path(result["python"]["Executable"]).is_file())
        self.assertEqual(result["probe"]["ExitCode"], 0)
        self.assertEqual(result["probe"]["Output"], ["42"])

    def test_old_module_and_old_runtime_probes_are_rejected(self):
        write_source(self.stage)
        probe = {"python": sys.executable, "version": [3, 11],
                 "package": str(self.stage / "kimeru" / "__init__.py"),
                 "suitability": str(self.stage / "kimeru" / "ai_suitability.py"),
                 "supports_kev": True}
        variants = [
            ("valid", {}),
            ("old package", {"package": str(self.source / "kimeru" / "__init__.py")}),
            ("old suitability", {"suitability": str(self.source / "kimeru" / "ai_suitability.py")}),
            ("old Python", {"python": str(self.source / ".python" / "python.exe")}),
            ("unsupported Python", {"version": [3, 9]}),
            ("Kev suitability missing", {"supports_kev": False}),
        ]
        for name, changes in variants:
            with self.subTest(name=name):
                supplied = dict(probe)
                supplied.update(changes)
                result = self.run_ps(
                    "function Invoke-KimeruPython {\n"
                    "    [pscustomobject]@{ExitCode=0;Output=@(($cfg.probe | ConvertTo-Json -Compress))}\n"
                    "}\n"
                    "$python = [pscustomobject]@{Executable=$cfg.python;Arguments=@()}\n"
                    "try { Test-KimeruRuntime -Python $python -StageRoot $cfg.stage; Emit-TestResult @{ok=$true} }\n"
                    "catch { Emit-TestResult @{ok=$false} }\n",
                    config={"probe": supplied},
                )
                self.assertEqual(result["ok"], name == "valid", name)

    def test_source_without_kev_suitability_is_rejected_by_real_python(self):
        write_source(self.stage)
        (self.stage / "kimeru" / "ai_suitability.py").write_text(
            "def requires_assessment(result, backend):\n    return backend.NAME == 'Jev'\n",
            encoding="utf-8",
        )
        result = self.run_ps(
            "$python = [pscustomobject]@{Executable=$cfg.python;Arguments=@()}\n"
            "try { Test-KimeruRuntime -Python $python -StageRoot $cfg.stage; Emit-TestResult @{ok=$true} }\n"
            "catch { Emit-TestResult @{ok=$false} }\n"
        )
        self.assertFalse(result["ok"], result)


class TestTaskAdapters(PowerShellFixture):
    def query(self, tasks, *, failure=False):
        return self.run_ps(
            "function Import-Module { }\n"
            "function Get-ScheduledTask {\n"
            "    if ($cfg.failure) { throw 'synthetic query failure' }\n"
            "    foreach ($task in $cfg.tasks) { $task }\n"
            "}\n"
            "try { $tasks = @(Get-KimeruScheduledTasks); Emit-TestResult @{ok=$true;tasks=$tasks} }\n"
            "catch { Emit-TestResult @{ok=$false} }\n",
            config={"tasks": tasks, "failure": failure},
        )

    def test_only_the_root_kimeru_tasks_are_included_and_enabled_is_preserved(self):
        action = {"Execute": "wscript.exe", "Arguments": '"C:\\synthetic\\run-daily.vbs"',
                  "WorkingDirectory": ""}
        tasks = [
            {"TaskName": "kimeru-daily", "TaskPath": "\\", "State": "Running", "Settings": {"Enabled": False}, "Actions": [action]},
            {"TaskName": "kimeru-trial-end", "TaskPath": "\\", "State": "Ready", "Settings": {"Enabled": True}, "Actions": []},
            {"TaskName": "kimeru-daily", "TaskPath": "\\another product\\", "State": "Ready", "Settings": {"Enabled": True}},
            {"TaskName": "unrelated", "TaskPath": "\\", "State": "Ready", "Settings": {"Enabled": True}},
        ]
        result = self.query(tasks)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tasks"], [
            {"Name": "kimeru-daily", "Enabled": False, "Running": True, "Actions": [action]},
            {"Name": "kimeru-trial-end", "Enabled": True, "Running": False, "Actions": []},
        ])

    def test_empty_tasks_are_distinct_from_failed_or_unknown_task_states(self):
        empty = self.query([])
        self.assertTrue(empty["ok"], empty)
        self.assertEqual(empty["tasks"], [])
        self.assertFalse(self.query([], failure=True)["ok"])
        unknown = [{"TaskName": "kimeru-daily", "TaskPath": "\\", "State": "Unknown", "Settings": {"Enabled": True}}]
        self.assertFalse(self.query(unknown)["ok"])


class TestSavedTaskContext(PowerShellFixture):
    def task(self, *, extra="", state=True, line=None, vbs_suffix="", actions=None):
        runner = self.out / "run-daily.vbs"
        if line is None:
            state_prefix = f'set "KIMERU_STATE_DIR={self.state}" && ' if state else ""
            line = (f'cmd /c {state_prefix}cd /d "{self.source}" && '
                    f'"{self.source / ".python" / "pythonw.exe"}" -m kimeru '
                    f'--out "{self.out}" --backend kev daily --once --send '
                    f'--inbox "{self.inbox}" {extra}').strip()
        vbs = ('WScript.Quit CreateObject("WScript.Shell").Run("'
               + line.replace('"', '""') + '", 0, True)\n' + vbs_suffix)
        runner.write_text(vbs, encoding="utf-16")
        if actions is None:
            actions = [{"Execute": "wscript.exe", "Arguments": f'"{runner}"',
                        "WorkingDirectory": ""}]
        return {"Name": "kimeru-daily", "Enabled": True, "Running": False, "Actions": actions}

    def resolve(self, tasks):
        return self.run_ps(
            "try { $context = Resolve-KimeruTaskContext -Tasks @($cfg.tasks); "
            "Emit-TestResult @{ok=$true;context=$context} }\n"
            "catch { Emit-TestResult @{ok=$false;message=$_.Exception.Message} }\n",
            config={"tasks": tasks},
        )

    def test_saved_paths_and_supported_daily_options_are_recovered_without_execution(self):
        self.out = self.base / "本番 記録"
        self.inbox = self.base / "取り込み フォルダー"
        self.state = self.base / "状態 フォルダー"
        for path in (self.out, self.inbox, self.state):
            path.mkdir()
        extra = ('--ado-org "https://dev.azure.com/synthetic" --ado-project "開発 チーム" '
                 '--subscription "synthetic-subscription" --brief-hour 9')
        task = self.task(extra=extra)
        before = (self.out / "run-daily.vbs").read_bytes()
        result = self.resolve([task])
        self.assertTrue(result["ok"], result)
        ctx = result["context"]
        self.assertEqual(Path(ctx["Out"]), self.out)
        self.assertEqual(Path(ctx["Inbox"]), self.inbox)
        self.assertEqual(Path(ctx["StateDir"]), self.state)
        self.assertEqual(Path(ctx["WorkingDirectory"]), self.source)
        self.assertEqual(ctx["DailyArguments"], [
            "--ado-org", "https://dev.azure.com/synthetic", "--ado-project", "開発 チーム",
            "--subscription", "synthetic-subscription", "--brief-hour", "9",
        ])
        self.assertEqual((self.out / "run-daily.vbs").read_bytes(), before)

    def test_absent_daily_task_and_absent_state_override_remain_distinct(self):
        absent = self.resolve([])
        self.assertTrue(absent["ok"], absent)
        self.assertFalse(absent["context"]["Out"])
        self.assertEqual(absent["context"]["DailyArguments"], [])
        parsed = self.resolve([self.task(state=False)])
        self.assertTrue(parsed["ok"], parsed)
        self.assertEqual(Path(parsed["context"]["Out"]), self.out)
        self.assertFalse(parsed["context"]["StateDir"])

    def test_unknown_actions_vbs_and_arguments_are_rejected(self):
        variants = [
            ("multiple actions", {"actions": [
                {"Execute": "wscript.exe", "Arguments": '"unused.vbs"', "WorkingDirectory": ""},
                {"Execute": "wscript.exe", "Arguments": '"unused.vbs"', "WorkingDirectory": ""},
            ]}),
            ("unknown executable", {"actions": [{"Execute": "cmd.exe", "Arguments": "/c echo never", "WorkingDirectory": ""}]}),
            ("extra VBS", {"vbs_suffix": 'WScript.Echo "must not execute"\n'}),
            ("unknown option", {"extra": "--unknown value"}),
            ("extra shell command", {"extra": "&& echo never"}),
            ("broken wrapper", {"line": "cmd /c malformed \""}),
        ]
        for name, params in variants:
            with self.subTest(name=name):
                result = self.resolve([self.task(**params)])
                self.assertFalse(result["ok"], result)


class TestAzureCliDiscovery(PowerShellFixture):
    def setUp(self):
        super().setUp()
        write_source(self.stage)
        shutil.copytree(ROOT / "kimeru", self.stage / "kimeru", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.executed = self.base / "az-was-executed.txt"

    def fake_az(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('@echo off\r\necho unexpected>"' + str(self.executed)
                        + '"\r\nexit /b 91\r\n', encoding="ascii")
        return path

    def resolve(self, *, explicit="", task_cwd="", path=""):
        result = self.run_ps(
            "$env:PATH = $cfg.test_path\n"
            "$env:KIMERU_AZ = $cfg.explicit_az\n"
            "$python = [pscustomobject]@{Executable=$cfg.python;Arguments=@()}\n"
            "$resolved = Resolve-KimeruAz -Python $python -StageRoot $cfg.stage "
            "-SourceRoot $cfg.source -TaskWorkingDirectory $cfg.task_cwd\n"
            "Emit-TestResult @{path=$resolved}\n",
            config={"explicit_az": str(explicit), "task_cwd": str(task_cwd), "test_path": str(path)},
        )
        self.assertFalse(self.executed.exists(), "Azure discovery must not execute az")
        return Path(result["path"]) if result["path"] else None

    def test_old_bundle_azure_cli_is_found_using_the_original_working_directory(self):
        old_az = self.fake_az(self.source.parent / "az" / "bin" / "az.cmd")
        self.assertEqual(self.resolve(), old_az)
        task_cwd = self.base / "another bundle" / "kimeru"
        task_cwd.mkdir(parents=True)
        task_az = self.fake_az(task_cwd.parent / "az" / "bin" / "az.cmd")
        self.assertEqual(self.resolve(task_cwd=task_cwd), task_az)

    def test_explicit_environment_and_config_azure_paths_keep_their_priority(self):
        self.fake_az(self.source.parent / "az" / "bin" / "az.cmd")
        path_az = self.fake_az(self.base / "path tools" / "az.cmd")
        configured = self.fake_az(self.base / "configured tools" / "az.cmd")
        explicit = self.fake_az(self.base / "environment tools" / "az.cmd")
        config_file = self.state / "config.json"
        config_file.write_text(json.dumps({"az": str(configured)}), encoding="utf-8")
        before = config_file.read_bytes()
        self.assertEqual(self.resolve(explicit=explicit, path=path_az.parent), explicit)
        self.assertEqual(self.resolve(path=path_az.parent), configured)
        self.assertEqual(config_file.read_bytes(), before)


class TestKevProbe(PowerShellFixture):
    def probe(self, *, url=KEV_URL, payload=None, error=None, status=200):
        from kimeru import backends, config

        if not hasattr(self, "probe_code"):
            self.probe_code = self.run_ps("Emit-TestResult (Get-KimeruKevProbeCode)\n")
        if payload is None:
            # Kev serve.py's /v1/models uses models/name, including these two aliases.
            payload = {"models": [{"name": "kev-latest"}, {"name": "jev-latest"}]}
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        response = io.BytesIO(raw)
        response.status = status
        direct = mock.Mock()
        direct.open.side_effect = error
        direct.open.return_value = response
        remote = mock.Mock()
        remote.open.side_effect = AssertionError("UNMOCKED_REMOTE_NETWORK")
        key_file = self.state / "synthetic-kev-key"
        key_file.write_text(TEST_KEY, encoding="utf-8")
        env = self.environment()
        env.update({"HTTP_PROXY": "http://proxy.invalid:3128", "HTTPS_PROXY": "http://proxy.invalid:3128",
                    "KIMERU_KEV_URL_REMOTE_OK": "1"})
        output = io.StringIO()
        with (mock.patch.dict(os.environ, env, clear=True),
              mock.patch.object(sys, "argv", ["probe", url, str(key_file), "5"]),
              mock.patch.object(config, "apply"),
              mock.patch.object(backends, "_DIRECT", direct),
              mock.patch.object(backends, "_REMOTE", remote),
              mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("UNMOCKED_NETWORK")),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(output)):
            exec(self.probe_code, {"__name__": "__main__"})
        remote.open.assert_not_called()
        self.assertNotIn(TEST_KEY, output.getvalue())
        return output.getvalue().strip(), direct

    def test_models_readiness_uses_authenticated_direct_loopback_only(self):
        for url in (KEV_URL, "http://localhost:8009/v1", "http://[::1]:8009/v1"):
            with self.subTest(url=url):
                result, direct = self.probe(url=url)
                self.assertEqual(result, "READY")
                direct.open.assert_called_once()
                request = direct.open.call_args.args[0]
                self.assertEqual(request.full_url, url + "/models")
                self.assertEqual(request.get_header("Authorization"), "Bearer " + TEST_KEY)
                self.assertEqual(direct.open.call_args.kwargs["timeout"], 5)

    def test_remote_and_ambiguous_urls_are_rejected_even_with_remote_permission(self):
        urls = ("https://example.invalid/v1", "http://127.0.0.1@outside.invalid/v1",
                "http://127.0.0.1:0/v1", "http://127.0.0.1:8009/v1?next=outside",
                "http://127.0.0.1:8009/v1#fragment", "http://127.0.0.1:8009/v1\n",
                "http://localhost\\outside.invalid/v1")
        for url in urls:
            with self.subTest(url=url):
                result, direct = self.probe(url=url)
                self.assertEqual(result, "INVALID")
                direct.open.assert_not_called()

    def test_redirects_authentication_and_malformed_models_do_not_trigger_startup(self):
        for code in (301, 302, 307, 401, 500):
            with self.subTest(http_code=code):
                error = urllib.error.HTTPError(KEV_URL + "/models", code, "synthetic", {}, None)
                self.assertEqual(self.probe(error=error)[0], "INVALID")
        for payload in (b"not JSON", {}, {"models": []}, {"models": [{"name": ""}]},
                        {"models": [{"id": "kev"}]}, {"data": [{"id": "kev"}]}):
            with self.subTest(payload=payload):
                self.assertEqual(self.probe(payload=payload)[0], "INVALID")
        self.assertEqual(self.probe(status=204)[0], "INVALID")

    def test_unreachable_server_is_distinct_from_invalid_server(self):
        for error in (urllib.error.URLError("synthetic refused connection"), TimeoutError()):
            with self.subTest(error=type(error).__name__):
                self.assertEqual(self.probe(error=error)[0], "UNAVAILABLE")


class TestKevReadiness(PowerShellFixture):
    def readiness(self, *, statuses, url="http://127.0.0.1:8009/v1", model="", start_failure=False):
        return self.run_ps(
            "$script:trace = New-Object 'System.Collections.Generic.List[object]'\n"
            "$script:clock = [DateTimeOffset]::Parse('2026-01-01T09:00:00+09:00')\n"
            "$script:reads = 0\n"
            "function Get-KimeruKevStatus($Python, $StageRoot, $Settings, $TimeoutSec) {\n"
            "    $script:trace.Add(@{kind='probe';timeout=$TimeoutSec})\n"
            "    $value = $cfg.statuses[[Math]::Min($script:reads, $cfg.statuses.Count - 1)]\n"
            "    $script:reads++; return $value\n"
            "}\n"
            "function Resolve-KimeruKevDir($SourceRoot, $TaskWorkingDirectory, $KevDir) {\n"
            "    $script:trace.Add(@{kind='resolve';source=$SourceRoot}); return $cfg.source\n"
            "}\n"
            "function Start-KimeruKev($Python, $StageRoot, $Settings, $KevDir, $KevModel) {\n"
            "    $script:trace.Add(@{kind='start';model=$KevModel})\n"
            "    if ($cfg.start_failure) { throw 'synthetic startup failure' }\n"
            "}\n"
            "function Get-KimeruNow { return $script:clock }\n"
            "function Wait-KimeruSeconds($Seconds) {\n"
            "    $script:trace.Add(@{kind='wait';seconds=$Seconds})\n"
            "    $script:clock = $script:clock.AddSeconds($Seconds)\n"
            "}\n"
            "$settings = [pscustomobject]@{Url=$cfg.url;KeyFile='synthetic-key-file'}\n"
            "try {\n"
            "    Ensure-KimeruKev -Python $null -StageRoot $cfg.stage -Settings $settings "
            "-SourceRoot $cfg.source -KevModel $cfg.model -KevWaitSec 6\n"
            "    Emit-TestResult @{ok=$true;trace=@($script:trace.ToArray())}\n"
            "} catch { Emit-TestResult @{ok=$false;trace=@($script:trace.ToArray())} }\n",
            config={"statuses": statuses, "url": url, "model": model, "start_failure": start_failure},
        )

    def test_running_model_is_preserved_even_when_another_model_is_requested(self):
        result = self.readiness(statuses=["READY"], model="kev-0.8b")
        self.assertTrue(result["ok"], result)
        self.assertEqual([call["kind"] for call in result["trace"]], ["probe"])

    def test_unavailable_server_starts_once_and_waits_for_readiness(self):
        for model in ("", "kev-4b", "kev-0.8b"):
            with self.subTest(model=model or "default"):
                result = self.readiness(statuses=["UNAVAILABLE", "UNAVAILABLE", "READY"], model=model)
                self.assertTrue(result["ok"], result)
                starts = [call for call in result["trace"] if call["kind"] == "start"]
                self.assertEqual(starts, [{"kind": "start", "model": model}])
                self.assertEqual(sum(call["seconds"] for call in result["trace"] if call["kind"] == "wait"), 2)

    def test_invalid_or_nonstandard_server_does_not_start_a_second_model(self):
        for params in ({"statuses": ["INVALID"]}, {"statuses": ["UNAVAILABLE"], "url": KEV_URL}):
            with self.subTest(params=params):
                result = self.readiness(**params)
                self.assertFalse(result["ok"], result)
                self.assertEqual([call["kind"] for call in result["trace"]], ["probe"])

    def test_startup_failure_and_readiness_timeout_stop_the_attempt(self):
        failed = self.readiness(statuses=["UNAVAILABLE"], start_failure=True)
        self.assertFalse(failed["ok"], failed)
        self.assertEqual([call["kind"] for call in failed["trace"]], ["probe", "resolve", "start"])
        timed_out = self.readiness(statuses=["UNAVAILABLE"])
        self.assertFalse(timed_out["ok"], timed_out)
        self.assertEqual(sum(call["seconds"] for call in timed_out["trace"] if call["kind"] == "wait"), 6)
        self.assertEqual(sum(call["kind"] == "start" for call in timed_out["trace"]), 1)


class TestKevStartup(PowerShellFixture):
    def test_real_start_adapter_reaches_a_fake_cmd_in_a_path_with_spaces(self):
        write_source(self.stage)
        shutil.copytree(ROOT / "kimeru", self.stage / "kimeru", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        kev_dir = self.base / "Kev bundle's folder"
        (kev_dir / "python").mkdir(parents=True)
        (kev_dir / "python" / "python.exe").write_bytes(b"existence check only; never executed")
        for model in ("kev-4b", "kev-0.8b"):
            (kev_dir / "models" / model).mkdir(parents=True)
            (kev_dir / "models" / model / "head.pt").write_bytes(b"synthetic model marker")
        received = kev_dir / "received.txt"
        key_status = kev_dir / "key-status.txt"
        (kev_dir / "start-kev.cmd").write_text(
            '@echo off\r\n> "%~dp0received.txt" echo model=%~1\r\n'
            '(if defined KEV_API_KEY (echo key-present) else (echo key-absent)) > "%~dp0key-status.txt"\r\n'
            'exit /b 0\r\n',
            encoding="ascii",
        )
        key_file = self.state / "synthetic-kev-key"
        key_file.write_text(TEST_KEY, encoding="utf-8")
        for model in ("", "kev-0.8b"):
            with self.subTest(model=model or "default"):
                received.unlink(missing_ok=True)
                key_status.unlink(missing_ok=True)
                result = self.run_ps(
                    "$python = [pscustomobject]@{Executable=$cfg.python;Arguments=@()}\n"
                    "$settings = [pscustomobject]@{Url='http://127.0.0.1:8009/v1';KeyFile=$cfg.key_file}\n"
                    "try {\n"
                    "    Start-KimeruKev -Python $python -StageRoot $cfg.stage -Settings $settings "
                    "-KevDir $cfg.kev_dir -KevModel $cfg.model\n"
                    "    $until = [DateTime]::UtcNow.AddSeconds(3)\n"
                    "    while (-not (Test-Path -LiteralPath $cfg.key_status) -and [DateTime]::UtcNow -lt $until) { Start-Sleep -Milliseconds 20 }\n"
                    "    Emit-TestResult @{ok=$true;received=(Test-Path -LiteralPath $cfg.received);parent_key_present=[bool]$env:KEV_API_KEY}\n"
                    "} catch { Emit-TestResult @{ok=$false;message=$_.Exception.Message} }\n",
                    config={"kev_dir": str(kev_dir), "key_file": str(key_file), "model": model,
                            "received": str(received), "key_status": str(key_status)},
                )
                self.assertTrue(result["ok"], result)
                self.assertTrue(result["received"], result)
                self.assertEqual(received.read_text(encoding="ascii").strip(), "model=" + model)
                self.assertEqual(key_status.read_text(encoding="ascii").strip(), "key-present")
                self.assertFalse(result["parent_key_present"])
                self.assertNotIn(TEST_KEY, received.read_text(encoding="ascii"))


WORKFLOW_ADAPTERS = r"""
$script:trace = New-Object 'System.Collections.Generic.List[object]'
$script:clock = [DateTimeOffset]::Parse('2026-01-01T09:00:00+09:00')
$script:taskReads = 0
$script:contextReads = 0
$script:taskEnabled = @{}
$script:disabled = $false
$script:originalPython = (Get-Command Invoke-KimeruPython).ScriptBlock
$env:KIMERU_AZ = $cfg.original_az
$env:KIMERU_KEV_URL = $cfg.original_kev_url
$env:KIMERU_KEV_KEY_FILE = $cfg.original_kev_key_file
$env:KIMERU_KEV_URL_REMOTE_OK = $cfg.original_kev_remote_ok
foreach ($task in $cfg.tasks) { $script:taskEnabled[$task.name] = [bool]$task.enabled }
function Trace-Call($kind, $details) {
    $script:trace.Add([pscustomobject]@{kind=$kind; details=$details; at=$script:clock.ToString('o')})
}
function Get-KimeruMainCommit {
    Trace-Call 'commit' $null
    return $cfg.commit
}
function Save-KimeruArchive($Commit, $Destination) {
    Trace-Call 'download' @{commit=$Commit; destination=$Destination}
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $Destination))
    if ($cfg.real_archive) {
        Copy-Item -LiteralPath $cfg.archive -Destination $Destination
    } else {
        [IO.File]::WriteAllText($Destination, 'synthetic archive')
    }
}
if (-not $cfg.real_archive) {
    function Expand-KimeruArchive($Archive, $Destination, $Commit) {
        Trace-Call 'expand' @{commit=$Commit; destination=$Destination}
        return $cfg.stage
    }
}
function Select-KimeruPython($SourceRoot, $StageRoot) {
    Trace-Call 'python' @{source=$SourceRoot; stage=$StageRoot}
    if ($cfg.python_missing) { throw ('synthetic selection failure ' + $env:TYPESAFE_API_KEY) }
    return [pscustomobject]@{Executable=$cfg.python; Arguments=@()}
}
if (-not $cfg.real_runtime) {
    function Test-KimeruRuntime($Python, $StageRoot) {
        Trace-Call 'runtime' @{stage=$StageRoot}
        if ($cfg.runtime_failure) { throw ('synthetic runtime failure ' + $env:TYPESAFE_API_KEY) }
    }
}
function Get-KimeruScheduledTasks {
    $script:taskReads++
    Trace-Call 'tasks' @{read=$script:taskReads}
    if ($cfg.task_query_failure -or ($cfg.task_query_failure_after_disable -and $script:disabled)) {
        throw 'synthetic task query failure'
    }
    foreach ($task in $cfg.tasks) {
        [pscustomobject]@{
            Name=$task.name
            Enabled=$script:taskEnabled[$task.name]
            Running=([bool]$task.running -and $script:taskReads -le $cfg.running_queries)
        }
    }
}
function Resolve-KimeruTaskContext($Tasks) {
    $script:contextReads++
    Trace-Call 'task_context' @{names=@($Tasks | ForEach-Object { $_.Name })}
    if ($cfg.context_failure) { throw 'synthetic unsupported saved launch' }
    $inheritedOut = $cfg.inherited_out
    if ($cfg.context_changes_after_update -and $script:contextReads -gt 1) {
        $inheritedOut = $cfg.out + '-changed-after-update'
    }
    return [pscustomobject]@{
        Out=$inheritedOut; Inbox=$cfg.inherited_inbox; StateDir=$cfg.inherited_state
        DailyArguments=@($cfg.inherited_arguments)
        WorkingDirectory=$cfg.inherited_working_directory
    }
}
function Resolve-KimeruAz($Python, $StageRoot, $SourceRoot, $TaskWorkingDirectory) {
    Trace-Call 'az_context' @{source=$SourceRoot;task_directory=$TaskWorkingDirectory}
    if ($cfg.selected_az) { return $cfg.selected_az }
    return $null
}
function Resolve-KimeruKevSettings($Python, $StageRoot, $SourceRoot, $TaskWorkingDirectory) {
    Trace-Call 'kev_settings' @{source=$SourceRoot;task_directory=$TaskWorkingDirectory}
    return [pscustomobject]@{Url='http://127.0.0.1:18999/v1';KeyFile=(Join-Path $cfg.state 'synthetic-key')}
}
function Ensure-KimeruKev($Python, $StageRoot, $Settings, $SourceRoot, $TaskWorkingDirectory, $KevDir, $KevWaitSec, $KevModel) {
    Trace-Call 'kev_ready' @{directory=$KevDir;timeout=$KevWaitSec;model=$KevModel}
    if ($cfg.kev_failure) { throw ('synthetic readiness failure ' + $env:TYPESAFE_API_KEY) }
}
function Set-KimeruTaskEnabled($Name, [bool]$Enabled) {
    Trace-Call 'set_task' @{name=$Name; enabled=$Enabled}
    if (-not $script:taskEnabled.ContainsKey($Name)) { throw 'attempt to touch an unrelated task' }
    $script:taskEnabled[$Name] = $Enabled
    if (-not $Enabled) { $script:disabled = $true }
}
function Invoke-KimeruPython($Python, [string[]]$Arguments, $WorkingDirectory, [switch]$Capture) {
    $kind = if ($Arguments -contains 'daily') {'daily'} elseif ($Arguments -contains 'report') {'report'} `
            elseif ($Arguments -contains 'validate') {'validate'} else {'probe'}
    Trace-Call $kind @{arguments=@($Arguments); directory=$WorkingDirectory; capture=[bool]$Capture; az=$env:KIMERU_AZ;
                      kev_url=$env:KIMERU_KEV_URL;kev_key_file=$env:KIMERU_KEV_KEY_FILE;kev_remote_ok=$env:KIMERU_KEV_URL_REMOTE_OK}
    if ($cfg.real_runtime -and $kind -in @('probe', 'validate')) {
        try {
            $actual = & $script:originalPython -Python $Python -Arguments $Arguments -WorkingDirectory $WorkingDirectory -Capture:$Capture
        } catch {
            Trace-Call 'real_python_error' @{message=$_.Exception.Message}
            throw
        }
        Trace-Call 'real_python_result' @{kind=$kind; exit=$actual.ExitCode; output=@($actual.Output)}
        return $actual
    }
    $rc = 0
    if ($kind -eq 'validate') { $rc = $cfg.validate_rc }
    if ($kind -eq 'daily') {
        $script:clock = $script:clock.AddSeconds($cfg.cycle_seconds)
        $rc = $cfg.daily_rc
    }
    if ($kind -eq 'report') { $rc = $cfg.report_rc }
    return [pscustomobject]@{ExitCode=[int]$rc; Output=@()}
}
function Get-KimeruNow { return $script:clock }
function Wait-KimeruSeconds([double]$Seconds) {
    Trace-Call 'wait' @{seconds=$Seconds}
    $script:clock = $script:clock.AddSeconds($Seconds)
}
$parameters = @{
    SourceRoot=$cfg.source
    DisableExistingTasks=[bool]$cfg.disable
}
if (-not $cfg.use_default_schedule) { $parameters.Hours=$cfg.hours; $parameters.Minutes=$cfg.minutes }
if ($cfg.explicit_out) { $parameters.Out = $cfg.out }
if ($cfg.explicit_inbox) { $parameters.Inbox = $cfg.inbox }
if ($cfg.explicit_state) { $parameters.StateDir = $cfg.state }
$rc = Invoke-KimeruDay @parameters
Emit-TestResult @{rc=$rc; calls=@($script:trace.ToArray()); task_state=$script:taskEnabled; state_env=$env:KIMERU_STATE_DIR; az_env=$env:KIMERU_AZ;
                  kev_url_env=$env:KIMERU_KEV_URL;kev_key_file_env=$env:KIMERU_KEV_KEY_FILE;kev_remote_ok_env=$env:KIMERU_KEV_URL_REMOTE_OK}
"""


class TestDayWorkflow(PowerShellFixture):
    def workflow(self, *, key=False, **changes):
        write_source(self.stage)
        config = {
            "tasks": [], "python_missing": False, "runtime_failure": False,
            "task_query_failure": False, "task_query_failure_after_disable": False,
            "running_queries": 0, "validate_rc": 0, "daily_rc": 0, "report_rc": 0,
            "cycle_seconds": 1200, "hours": 1, "minutes": 5, "disable": False,
            "real_archive": False, "real_runtime": False, "archive": "",
            "context_failure": False, "inherited_out": "", "inherited_inbox": "", "inherited_state": "",
            "inherited_arguments": [], "explicit_out": True, "explicit_inbox": True, "explicit_state": True,
            "context_changes_after_update": False,
            "inherited_working_directory": "", "original_az": "", "selected_az": "",
            "kev_failure": False, "use_default_schedule": False,
            "original_kev_url": "", "original_kev_key_file": "", "original_kev_remote_ok": "",
        }
        config.update(changes)
        result = self.run_ps(WORKFLOW_ADAPTERS, config=config, key=key, timeout=45)
        self.assertNotIn(KEV_URL, self.last_console_output)
        return result

    @staticmethod
    def calls(result, kind):
        return [call for call in result["calls"] if call["kind"] == kind]

    def test_update_then_run_kev_with_explicit_data_paths_until_deadline(self):
        record = self.out / "decisions.jsonl"
        record.write_bytes(b'{"preserve":"existing record"}\n')
        config = self.state / "config.json"
        config.write_bytes(b'{"writer":""}')
        source_before = (self.source / "README.md").read_bytes()
        result = self.workflow()
        self.assertEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "download")[0]["details"]["commit"], COMMIT)
        daily = self.calls(result, "daily")
        self.assertEqual(len(daily), 3, result)
        for call in daily:
            args = call["details"]["arguments"]
            self.assertEqual(args[args.index("--backend") + 1], "kev")
            self.assertEqual(Path(args[args.index("--out") + 1]), self.out)
            self.assertEqual(Path(args[args.index("--inbox") + 1]), self.inbox)
            self.assertEqual(args[args.index("--interval") + 1], "300")
            self.assertIn("--once", args)
            self.assertIn("--send", args)
            self.assertEqual(Path(call["details"]["directory"]), self.stage)
        waits = self.calls(result, "wait")
        self.assertEqual([wait["details"]["seconds"] for wait in waits], [300, 300])
        self.assertEqual(len(self.calls(result, "report")), 1)
        kinds = [call["kind"] for call in result["calls"]]
        self.assertLess(kinds.index("validate"), kinds.index("daily"))
        self.assertEqual(record.read_bytes(), b'{"preserve":"existing record"}\n')
        self.assertEqual(config.read_bytes(), b'{"writer":""}')
        self.assertEqual((self.source / "README.md").read_bytes(), source_before)

    def test_typesafe_key_is_not_required_for_local_kev(self):
        result = self.workflow(key=False)
        self.assertEqual(result["rc"], 0, result)
        self.assertTrue(self.calls(result, "daily"), result)
        self.assertTrue(all(call["details"]["arguments"][call["details"]["arguments"].index("--backend") + 1] == "kev"
                            for call in self.calls(result, "daily")))

    def test_default_day_is_eight_hours_with_five_minute_waits(self):
        result = self.workflow(use_default_schedule=True, cycle_seconds=0)
        self.assertEqual(result["rc"], 0, result)
        daily = self.calls(result, "daily")
        self.assertEqual(len(daily), 96)
        self.assertEqual(daily[0]["at"], "2026-01-01T09:00:00.0000000+09:00")
        self.assertEqual(daily[-1]["at"], "2026-01-01T16:55:00.0000000+09:00")
        self.assertEqual([call["details"]["seconds"] for call in self.calls(result, "wait")], [300] * 96)
        self.assertEqual(self.calls(result, "kev_ready")[0]["details"]["timeout"], 600)

    def test_bundle_beside_the_launcher_is_used_instead_of_the_saved_source(self):
        self.make_bundle(self.launcher_root)
        (self.source / "kimeru-update.json").write_text("invalid old source manifest", encoding="utf-8")
        result = self.workflow(real_archive=True, cycle_seconds=3600)
        self.assertEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "commit"), [])
        self.assertEqual(self.calls(result, "download"), [])
        daily_root = Path(self.calls(result, "daily")[0]["details"]["directory"])
        self.assertEqual(daily_root.name, "kimeru-source")
        self.assertTrue(daily_root.is_relative_to(self.state))
        self.assertTrue((daily_root / "kimeru" / "ai_suitability.py").is_file())

    def test_typesafe_key_does_not_select_jev(self):
        result = self.workflow(key=True)
        self.assertEqual(result["rc"], 0, result)
        self.assertTrue(self.calls(result, "daily"), result)
        for call in self.calls(result, "daily"):
            args = call["details"]["arguments"]
            self.assertEqual(args[args.index("--backend") + 1], "kev")
            self.assertNotIn("jev", args)

    def test_missing_python_stops_before_task_changes_or_live_execution(self):
        result = self.workflow(key=True, python_missing=True)
        self.assertNotEqual(result["rc"], 0, result)
        for kind in ("daily", "set_task"):
            self.assertEqual(self.calls(result, kind), [], result)

    def test_runtime_failure_stops_before_task_changes(self):
        result = self.workflow(key=True, runtime_failure=True)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "set_task"), [])
        self.assertEqual(self.calls(result, "daily"), [])

    def test_kev_startup_or_readiness_failure_stops_before_live_execution(self):
        tasks = [{"name": "kimeru-daily", "enabled": True, "running": False}]
        result = self.workflow(key=True, tasks=tasks, disable=True, kev_failure=True)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "daily"), [])
        self.assertEqual(self.calls(result, "set_task"), [])
        self.assertTrue(result["task_state"]["kimeru-daily"])

    def test_enabled_schedule_requires_the_explicit_disable_switch(self):
        tasks = [{"name": "kimeru-daily", "enabled": True, "running": False}]
        result = self.workflow(tasks=tasks)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "set_task"), [])
        self.assertEqual(self.calls(result, "daily"), [])
        self.assertTrue(result["task_state"]["kimeru-daily"])

    def test_task_query_error_is_not_treated_as_no_task(self):
        result = self.workflow(task_query_failure=True, disable=True)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "daily"), [])

    def test_unknown_saved_launch_stops_before_download_and_task_changes(self):
        result = self.workflow(context_failure=True, disable=True)
        self.assertNotEqual(result["rc"], 0, result)
        for kind in ("download", "set_task", "daily"):
            self.assertEqual(self.calls(result, kind), [], result)

    def test_saved_launch_changed_during_update_stops_before_disabling_tasks(self):
        tasks = [{"name": "kimeru-daily", "enabled": True, "running": False}]
        result = self.workflow(tasks=tasks, disable=True, context_changes_after_update=True)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual(len(self.calls(result, "download")), 1)
        self.assertEqual(self.calls(result, "set_task"), [])
        self.assertEqual(self.calls(result, "daily"), [])
        self.assertTrue(result["task_state"]["kimeru-daily"])

    def test_saved_launch_paths_and_daily_arguments_reach_the_new_cycle(self):
        inherited_out = self.base / "scheduled output"
        inherited_inbox = self.base / "scheduled inbox"
        inherited_state = self.base / "scheduled state"
        arguments = ["--ado-org", "https://dev.azure.com/synthetic", "--ado-project", "開発 チーム",
                     "--subscription", "synthetic-subscription", "--brief-hour", "9"]
        result = self.workflow(
            inherited_out=str(inherited_out), inherited_inbox=str(inherited_inbox),
            inherited_state=str(inherited_state), inherited_arguments=arguments,
            explicit_out=False, explicit_inbox=False, explicit_state=False,
        )
        self.assertEqual(result["rc"], 0, result)
        daily = self.calls(result, "daily")[0]["details"]["arguments"]
        self.assertEqual(Path(daily[daily.index("--out") + 1]), inherited_out)
        self.assertEqual(Path(daily[daily.index("--inbox") + 1]), inherited_inbox)
        for flag, value in zip(arguments[::2], arguments[1::2]):
            self.assertEqual(daily.count(flag), 1)
            self.assertEqual(daily[daily.index(flag) + 1], value)
        downloaded = self.calls(result, "download")[0]["details"]["destination"]
        self.assertEqual(Path(downloaded).parents[2], inherited_state)
        self.assertEqual(result["state_env"], str(self.state))

    def test_explicit_data_paths_override_saved_launch_paths(self):
        result = self.workflow(
            inherited_out=str(self.base / "unused output"),
            inherited_inbox=str(self.base / "unused inbox"),
            inherited_state=str(self.base / "unused state"),
        )
        self.assertEqual(result["rc"], 0, result)
        daily = self.calls(result, "daily")[0]["details"]["arguments"]
        self.assertEqual(Path(daily[daily.index("--out") + 1]), self.out)
        self.assertEqual(Path(daily[daily.index("--inbox") + 1]), self.inbox)
        downloaded = self.calls(result, "download")[0]["details"]["destination"]
        self.assertEqual(Path(downloaded).parents[2], self.state)

    def test_selected_azure_cli_is_applied_only_to_the_launched_run(self):
        original = str(self.base / "original az.cmd")
        selected = str(self.base / "selected az.cmd")
        result = self.workflow(original_az=original, selected_az=selected)
        self.assertEqual(result["rc"], 0, result)
        self.assertTrue(all(call["details"]["az"] == selected for call in self.calls(result, "daily")))
        self.assertEqual(result["az_env"], original)

    def test_kev_connection_environment_is_applied_only_to_the_launched_run(self):
        original_url = "http://127.0.0.1:18888/v1"
        original_key_file = str(self.state / "original-kev-key")
        result = self.workflow(original_kev_url=original_url, original_kev_key_file=original_key_file,
                               original_kev_remote_ok="1")
        self.assertEqual(result["rc"], 0, result)
        for call in self.calls(result, "daily"):
            self.assertEqual(call["details"]["kev_url"], KEV_URL)
            self.assertEqual(Path(call["details"]["kev_key_file"]), self.state / "synthetic-key")
            self.assertEqual(call["details"]["kev_remote_ok"], "0")
        self.assertEqual(result["kev_url_env"], original_url)
        self.assertEqual(result["kev_key_file_env"], original_key_file)
        self.assertEqual(result["kev_remote_ok_env"], "1")

    def test_disabled_tasks_are_not_reenabled_after_the_day(self):
        tasks = [{"name": "kimeru-daily", "enabled": False, "running": False}]
        result = self.workflow(tasks=tasks)
        self.assertEqual(result["rc"], 0, result)
        self.assertEqual(self.calls(result, "set_task"), [])
        self.assertFalse(result["task_state"]["kimeru-daily"])

    def test_existing_cycle_finishes_before_the_first_live_attempt(self):
        tasks = [{"name": "kimeru-daily", "enabled": True, "running": True},
                 {"name": "kimeru-trial-end", "enabled": True, "running": False}]
        result = self.workflow(tasks=tasks, disable=True, running_queries=3)
        self.assertEqual(result["rc"], 0, result)
        changes = self.calls(result, "set_task")
        self.assertEqual({call["details"]["name"] for call in changes},
                         {"kimeru-daily", "kimeru-trial-end"})
        self.assertTrue(all(not call["details"]["enabled"] for call in changes))
        kinds = [call["kind"] for call in result["calls"]]
        self.assertLess(kinds.index("wait"), kinds.index("daily"))
        self.assertTrue(all(not value for value in result["task_state"].values()))

    def test_prelive_failure_restores_previously_enabled_tasks(self):
        tasks = [{"name": "kimeru-daily", "enabled": True, "running": True}]
        result = self.workflow(tasks=tasks, disable=True, task_query_failure_after_disable=True)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual([call["details"]["enabled"] for call in self.calls(result, "set_task")],
                         [False, True])
        self.assertEqual(self.calls(result, "daily"), [])
        self.assertTrue(result["task_state"]["kimeru-daily"])

    def test_failed_cycle_stops_and_reports_without_restoring_old_schedule(self):
        tasks = [{"name": "kimeru-daily", "enabled": True, "running": False}]
        result = self.workflow(tasks=tasks, disable=True, daily_rc=1)
        self.assertNotEqual(result["rc"], 0, result)
        self.assertEqual(len(self.calls(result, "daily")), 1)
        self.assertEqual(len(self.calls(result, "report")), 1)
        self.assertEqual(self.calls(result, "wait"), [])
        self.assertFalse(result["task_state"]["kimeru-daily"])
        self.assertEqual([call["details"]["enabled"] for call in self.calls(result, "set_task")], [False])

    def test_actual_staged_app_imports_and_validates_with_system_python(self):
        archive = self.base / "actual-source.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            for folder in ("kimeru", "graphs", "playbooks"):
                for path in (ROOT / folder).rglob("*"):
                    if path.is_file() and "__pycache__" not in path.parts:
                        zipped.write(path, f"pm-decision-{COMMIT}/" + path.relative_to(ROOT).as_posix())
            for name in ("README.md", "pyproject.toml"):
                zipped.write(ROOT / name, f"pm-decision-{COMMIT}/{name}")
        result = self.workflow(real_archive=True, real_runtime=True,
                               archive=str(archive), cycle_seconds=3600)
        self.assertEqual(result["rc"], 0, result)
        actual = self.calls(result, "real_python_result")
        self.assertEqual({call["details"]["kind"] for call in actual}, {"probe", "validate"})
        self.assertTrue(all(call["details"]["exit"] == 0 for call in actual), result)
        probe = next(call for call in actual if call["details"]["kind"] == "probe")
        evidence = json.loads("\n".join(probe["details"]["output"]))
        self.assertEqual(Path(evidence["python"]), Path(sys.executable))
        self.assertNotEqual(Path(evidence["package"]).parent.parent, self.source)
        self.assertEqual(Path(evidence["package"]).parent.parent,
                         Path(evidence["suitability"]).parent.parent)
        self.assertEqual(len(self.calls(result, "daily")), 1)


if __name__ == "__main__":
    unittest.main()
