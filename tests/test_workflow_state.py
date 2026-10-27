"""Exercise the actual workflow's restore/save shell against a local Git remote."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BASH = (r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash"))


def scripts():
    text = (ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8")
    result = {}
    for chunk in text.split("      - name: ")[1:]:
        name = chunk.splitlines()[0]
        match = re.search(r"        run: \|\n((?:          .*\n|\n)+)", chunk)
        if match:
            result[name] = "\n".join(line[10:] for line in match.group(1).splitlines())
    return result


@unittest.skipUnless(BASH and Path(BASH).exists() and shutil.which("git"), "Git and Bash are needed for workflow integration")
class WorkflowStateTests(unittest.TestCase):
    def test_state_branch_roundtrip_preserves_main_and_excludes_env(self):
        with tempfile.TemporaryDirectory(prefix="flight-watch-workflow-") as temp:
            base = Path(temp)
            remote, working, runner = base / "remote.git", base / "work with spaces", base / "runner"
            working.mkdir()
            runner.mkdir()
            env = os.environ.copy()
            env["RUNNER_TEMP"] = runner.as_posix()
            # Do not let callers' Git index overrides influence this fixture.
            env.pop("GIT_INDEX_FILE", None)

            def run(*args):
                return subprocess.run(args, cwd=working, env=env, text=True, encoding="utf-8",
                                      capture_output=True, check=True).stdout.strip()

            run("git", "init", "--bare", str(remote))
            run("git", "init", "-b", "main")
            run("git", "config", "user.name", "test")
            run("git", "config", "user.email", "test@example.invalid")
            (working / "README.md").write_text("main source", encoding="utf-8")
            (working / ".env").write_text("not-a-real-secret", encoding="utf-8")
            run("git", "add", "README.md")
            run("git", "commit", "-m", "source")
            original = run("git", "rev-parse", "HEAD")
            run("git", "remote", "add", "origin", str(remote))
            run("git", "push", "-u", "origin", "main")
            steps = scripts()
            restore = steps["Restore private observation state"]
            save = steps["Save acknowledged notifications and observations"]
            for script in steps.values():
                run(BASH, "-n", "-c", script)
            run(BASH, "-c", restore)
            data = working / "data"
            (data / "last_run.json").write_text('{"status":"sent"}', encoding="utf-8")
            (data / "seen.json").write_text('{"ticket":{"date":"2026-10-23","price":6200}}', encoding="utf-8")
            (data / 'candidate_coverage.json').write_text('{"groups":{"JP":{"planned_routes":34}}}', encoding='utf-8')
            (data / 'manual_review.json').write_text('{"cities":[]}', encoding='utf-8')
            (data / 'manual_review.md').write_text('Cached prices, baggage unconfirmed', encoding='utf-8')
            (data / 'destination_history.json').write_text('{"version":1,"routes":{"TPE|HKG":{"best":{"price":4652}}}}', encoding='utf-8')
            (data / 'flight-prices.html').write_text('<table><tr><td>4652</td></tr></table>', encoding='utf-8')
            (data / "unapproved-debug.txt").write_text('do not upload raw data', encoding='utf-8')
            run(BASH, "-c", save)
            first = run("git", "rev-parse", "origin/flight-state")
            files = run("git", "ls-tree", "-r", "--name-only", first).splitlines()
            self.assertEqual(files, ["data/candidate_coverage.json", "data/destination_history.json", "data/flight-prices.html", "data/last_run.json", "data/manual_review.json", "data/manual_review.md", "data/seen.json"])
            self.assertEqual(run("git", "rev-parse", "HEAD"), original)
            for path in data.iterdir():
                path.unlink()
            run(BASH, "-c", restore)
            self.assertIn('"price":6200', (data / "seen.json").read_text(encoding="utf-8"))
            self.assertIn('"planned_routes":34', (data / 'candidate_coverage.json').read_text(encoding='utf-8'))
            self.assertIn('baggage unconfirmed', (data / 'manual_review.md').read_text(encoding='utf-8'))
            self.assertIn('4652', (data / 'destination_history.json').read_text(encoding='utf-8'))
            self.assertIn('<table>', (data / 'flight-prices.html').read_text(encoding='utf-8'))
            (data / "seen.json").write_text('{"ticket":{"date":"2026-10-23","price":5500}}', encoding="utf-8")
            run(BASH, "-c", save)
            second = run("git", "rev-parse", "origin/flight-state")
            self.assertNotEqual(first, second)
            self.assertEqual(run("git", "rev-parse", second + "^"), first)
            self.assertEqual(run("git", "rev-parse", "HEAD"), original)
            self.assertEqual((working / ".env").read_text(), "not-a-real-secret")


if __name__ == "__main__":
    unittest.main()
