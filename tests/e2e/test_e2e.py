"""End-to-end tests of multi_agent.py and usage.py against the real pi.

They catch Pi releases that break the pi flags, RPC commands and events, and
session files that the scripts rely on. Run them with `make e2e`, which
installs the pi version pinned in package-lock.json.

pi runs with temporary HOME, agent, state and project directories, so the
user's settings, extensions and skills are not loaded. The models in
scripted-model.ts answer without calling a provider.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SCRIPTS = os.path.join(ROOT, "skills", "multi-agent", "scripts")
MULTI_AGENT = os.path.join(SCRIPTS, "multi_agent.py")
USAGE = os.path.join(SCRIPTS, "usage.py")
PI = os.path.join(ROOT, "node_modules", ".bin", "pi")
MODEL = "e2e/scripted"
DEFAULT_MODEL_ID = "default"
FOOTER = "\n\n--- multi-agent ---\n"
# A run takes about a second. The limits only keep a broken pi from hanging
# the suite; `wait` gets less time than the command that runs it.
COMMAND_TIMEOUT_S = 20
WAIT_TIMEOUT = "15"

APPEND_PROFILE = """\
---
model: e2e/scripted
thinking: high
tools: read, bash, e2e_dialog
---
E2E-APPEND-MARKER
"""

REPLACE_PROFILE = """\
---
model: e2e/scripted
prompt_mode: replace
disallowed_tools: bash
---
E2E-REPLACE-MARKER
"""


def setUpModule():
    if not os.path.exists(PI):
        raise RuntimeError(f"{PI} is missing; run `make e2e`")


def wait_until(predicate, timeout=COMMAND_TIMEOUT_S, interval=0.1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(interval)
    raise AssertionError(f"condition not met within {timeout}s")


class E2ETest(unittest.TestCase):
    def setUp(self):
        # Keep the Unix socket path short even when TMPDIR is long.
        self.tmp = tempfile.mkdtemp(prefix="multi-agent-e2e-", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = os.path.join(self.tmp, "home")
        self.agent_dir = os.path.join(self.tmp, "agent")
        self.project = os.path.join(self.tmp, "project")
        for path in (home, self.project):
            os.makedirs(path)
        os.makedirs(os.path.join(self.agent_dir, "extensions"))
        shutil.copy(
            os.path.join(HERE, "scripted-model.ts"),
            os.path.join(self.agent_dir, "extensions"),
        )
        self.write(os.path.join(self.agent_dir, "agents", "e2e.md"), APPEND_PROFILE)
        self.write(
            os.path.join(self.project, ".pi", "agents", "e2e-replace.md"),
            REPLACE_PROFILE,
        )
        self.write(os.path.join(self.project, "AGENTS.md"), "E2E-CONTEXT-MARKER\n")
        self.write(
            os.path.join(self.agent_dir, "settings.json"),
            json.dumps({"defaultProvider": "e2e", "defaultModel": DEFAULT_MODEL_ID}),
        )
        self.env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": home,
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "PI_CODING_AGENT_DIR": self.agent_dir,
            "PI_MULTI_AGENT_PI_BIN": PI,
            "PI_OFFLINE": "1",
            "PWD": self.project,
        }
        # Stops background jobs that a failed test left running.
        self.addCleanup(self.cli, "kill", "--all")

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def cli(self, *args, script=MULTI_AGENT, env=None):
        return subprocess.run(
            [sys.executable, script, *args],
            cwd=self.project,
            env=dict(self.env, **(env or {})),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=COMMAND_TIMEOUT_S,
        )

    def ok(self, *args, **kwargs):
        result = self.cli(*args, **kwargs)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def report(self, output):
        """The scripted model's report and the footer fields of a job's result."""
        text, footer = output.split(FOOTER, 1)
        fields = dict(line.split(": ", 1) for line in footer.splitlines())
        return json.loads(text), fields

    def run_job(self, *args, **kwargs):
        report, fields = self.report(self.ok("run", *args, **kwargs))
        self.assertEqual(fields["status"], "done")
        return report, fields

    def status(self, name):
        output = self.ok("status", name)
        return dict(line.split(": ", 1) for line in output.splitlines())

    def wait_for_progress(self, name, text):
        wait_until(lambda: text in self.ok("peek", name))

    def test_append_profile_reaches_pi(self):
        report, fields = self.run_job("--profile", "e2e", "--name", "append", "hello")
        self.assertEqual(fields["model"], MODEL)
        self.assertEqual(report["prompts"], ["hello"])
        self.assertEqual(report["tools"], ["read", "bash", "e2e_dialog"])
        self.assertEqual(report["thinking"], "high")
        prompt = report["systemPrompt"]
        self.assertIn("E2E-APPEND-MARKER", prompt)
        self.assertIn("E2E-CONTEXT-MARKER", prompt)
        self.assertIn("You are an agent named append", prompt)

    def test_replace_profile_reaches_pi(self):
        report, _fields = self.run_job("--profile", "e2e-replace", "hello")
        prompt = report["systemPrompt"]
        self.assertIn("E2E-REPLACE-MARKER", prompt)
        self.assertNotIn("E2E-CONTEXT-MARKER", prompt)
        self.assertIn("You are an agent named", prompt)
        self.assertIn("read", report["tools"])
        self.assertNotIn("bash", report["tools"])

    def test_run_options_reach_pi(self):
        _, default_fields = self.run_job("hello")
        self.assertEqual(default_fields["model"], f"e2e/{DEFAULT_MODEL_ID}")

        report, fields = self.run_job("--model", MODEL, "--thinking", "low", "hello")
        self.assertEqual(fields["model"], MODEL)
        self.assertEqual(fields["profile"], "general-purpose")
        self.assertEqual(report["thinking"], "low")

    def test_resume_and_fork_continue_the_conversation(self):
        self.run_job("--profile", "e2e", "--name", "first", "one")
        report, _fields = self.report(self.ok("resume", "first", "two"))
        self.assertEqual(report["prompts"], ["one", "two"])

        session_file = self.status("first")["session_file"]
        self.assertTrue(os.path.isfile(session_file), session_file)
        report, _fields = self.run_job(
            "--profile",
            "e2e",
            "--fork",
            "three",
            env={"PI_SESSION_FILE": session_file},
        )
        self.assertEqual(report["prompts"], ["one", "two", "three"])

    def test_dialog_is_cancelled(self):
        report, _fields = self.run_job("--profile", "e2e", "--name", "ask", "dialog")
        self.assertEqual(report["toolResults"], ["confirmed: false"])
        self.assertIn("denied: E2E dialog", self.ok("peek", "ask"))

    def test_steer_reaches_a_running_agent(self):
        go = os.path.join(self.tmp, "go")
        self.ok(
            "run",
            "--profile",
            "e2e",
            "--name",
            "steered",
            "--background",
            f"bash: while [ ! -e {go} ]; do sleep 0.05; done; echo released",
        )
        self.wait_for_progress("steered", "bash while")
        self.assertIn("steer: queued", self.ok("steer", "steered", "also this"))
        self.write(go, "")
        report, fields = self.report(
            self.ok("wait", "steered", "--timeout", WAIT_TIMEOUT)
        )
        self.assertEqual(fields["status"], "done")
        self.assertEqual(report["prompts"][-1], "also this")
        self.assertIn("released", report["toolResults"][0])

    def test_abort_stops_a_running_agent(self):
        self.ok(
            "run",
            "--profile",
            "e2e",
            "--name",
            "aborted",
            "--background",
            "bash: sleep 60",
        )
        self.wait_for_progress("aborted", "bash sleep 60")
        self.assertIn("abort: requested", self.ok("abort", "aborted"))
        result = self.cli("wait", "aborted", "--timeout", WAIT_TIMEOUT)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("\nstatus: aborted\n", result.stdout)

    def test_usage_report_reads_the_sessions(self):
        self.run_job("--profile", "e2e", "--name", "counted", "hello")
        data = json.loads(self.ok("session", "--json", "--all", script=USAGE))
        rows = [row for row in data["rows"] if row.get("job") == "counted"]
        self.assertEqual(len(rows), 1, data["rows"])
        row = rows[0]
        self.assertEqual(row["profile"], "e2e")
        self.assertGreater(row["total_tokens"], 0)
        self.assertEqual(row["models"], [MODEL])


if __name__ == "__main__":
    unittest.main()
