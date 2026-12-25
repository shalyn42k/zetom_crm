# claude
# To-do line 4: docker/followup_scheduler.sh waits until the database has
# every migration before the first run, and a failed run is reported, not
# hidden behind `|| true`. The script runs with fake `python` and `sleep` on
# PATH: `python` logs its arguments, `sleep` stops the script after N calls.
import os
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / "docker" / "followup_scheduler.sh"

FAKE_PYTHON = """#!/bin/sh
echo "$*" >> "$FAKE_DIR/calls"
case "$*" in
  *"migrate --check"*)
    n=$(cat "$FAKE_DIR/pending" 2>/dev/null || echo 0)
    if [ "$n" -gt 0 ]; then echo $((n - 1)) > "$FAKE_DIR/pending"; exit 1; fi
    exit 0 ;;
  *create_followup_reminders*) exit "${FAKE_RUN_EXIT:-0}" ;;
esac
"""

FAKE_SLEEP = """#!/bin/sh
n=$(( $(cat "$FAKE_DIR/sleeps" 2>/dev/null || echo 0) + 1 ))
echo $n > "$FAKE_DIR/sleeps"
if [ "$n" -ge "$FAKE_MAX_SLEEPS" ]; then kill -TERM $PPID; fi
"""


# claude
class FollowupSchedulerScriptTests(SimpleTestCase):
    def _run(self, pending=0, run_exit=0, max_sleeps=3):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("python", FAKE_PYTHON), ("sleep", FAKE_SLEEP)):
                path = Path(tmp) / name
                path.write_text(body)
                path.chmod(0o755)
            (Path(tmp) / "pending").write_text(str(pending))
            env = {
                **os.environ,
                "PATH": f"{tmp}:{os.environ['PATH']}",
                "FAKE_DIR": tmp,
                "FAKE_RUN_EXIT": str(run_exit),
                "FAKE_MAX_SLEEPS": str(max_sleeps),
            }
            proc = subprocess.run(
                ["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30
            )
            calls = (Path(tmp) / "calls").read_text().splitlines()
        return calls, proc.stdout + proc.stderr

    def test_waits_for_migrations_before_first_run(self):
        calls, _out = self._run(pending=2, max_sleeps=3)
        first_run = next(
            i for i, c in enumerate(calls) if "create_followup_reminders" in c
        )
        checks = [c for c in calls[:first_run] if "migrate --check" in c]
        self.assertEqual(len(checks), 3, calls)  # two "not yet", then ready

    def test_failed_run_is_reported_and_loop_goes_on(self):
        calls, out = self._run(run_exit=3, max_sleeps=2)
        runs = [c for c in calls if "create_followup_reminders" in c]
        self.assertEqual(len(runs), 2, calls)  # the loop survived the failure
        self.assertIn("create_followup_reminders failed (exit 3)", out)
