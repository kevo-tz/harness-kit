"""Tests for the PreToolUse `gate` hook and the installer, in throwaway folders.

Run: python3 -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from test_record import ENV, hk, make_repo, sh

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "install.sh")


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        make_repo(self.repo)
        os.makedirs(os.path.join(self.tmp, "plain"))
        env = mock.patch.dict(os.environ, {"HARNESS_KIT": ""})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        subprocess.run(["rm", "-rf", self.tmp])

    def run_gate(self, tool, tin, cwd=None):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = hk.gate({"tool_name": tool, "tool_input": tin, "cwd": cwd or self.repo})
        return code

    def bash(self, cmd, cwd=None):
        return self.run_gate("Bash", {"command": cmd}, cwd)

    def approve(self):
        hk.write_marker(self.repo, hk.fingerprint(self.repo))

    # -- commits that must be blocked without approval
    def test_every_spelling_of_a_commit_is_blocked_until_approved(self):
        sh(self.repo, "git", "config", "alias.ci", "commit -v")
        cmds = ["git commit -m x", "/usr/bin/git commit -m x", 'sh -c "git commit -m x"',
                "(cd . && git commit -m x)", f"git -C {self.repo} commit -m x",
                "git -c alias.x=commit x", "git ci", "git -c user.name=a commit",
                f"cd {self.tmp} && cd repo && git commit -m x", "echo hi; git commit -am x",
                "git commit-tree HEAD^{tree} -m x"]
        for cmd in cmds:
            self.assertEqual(self.bash(cmd), 2, cmd)
        self.approve()
        for cmd in cmds:
            self.assertEqual(self.bash(cmd), 0, cmd)

    def test_an_edit_after_approval_blocks_again(self):
        self.approve()
        with open(os.path.join(self.repo, "a.txt"), "a") as f:
            f.write("more\n")
        self.assertEqual(self.bash("git commit -m x"), 2)

    def test_a_repo_that_cannot_be_told_is_blocked_not_waved_through(self):
        self.approve()  # even an approved cwd must not stand in for an unknown target
        for cmd in ['cd "$X" && git commit -m x', "cd - && git commit -m x",
                    "cd $(mktemp -d) && git commit -m x", "git -C $D commit -m x",
                    "git --git-dir=/elsewhere/.git commit -m x", "git --work-tree /w commit -m x",
                    "GIT_DIR=/elsewhere/.git git commit -m x", "cd ~no-such-user-hk && git commit -m x",
                    "git -C does-not-exist commit -m x"]:
            self.assertEqual(self.bash(cmd), 2, cmd)

    def test_an_unknown_repo_never_crashes_the_gate(self):
        sh(self.repo, "git", "config", "alias.ci", "commit -v")
        self.approve()
        for cmd in ['cd "$X" && git ci', "GIT_DIR=x git ci", 'cd "$X" && git mystery']:
            self.assertEqual(self.bash(cmd), 2, cmd)
        for cmd in ['cd "$X" && git ls-tree HEAD', "GIT_DIR=x git cat-file -p HEAD", 'cd "$X" && ls',
                    'cd "$X" && git ls-remote --heads origin main', 'cd "$X" && git reflog -1',
                    'cd "$X" && git fetch -q --prune && git branch -a']:
            self.assertEqual(self.bash(cmd), 0, cmd)

    def test_a_crash_inside_the_gate_blocks_a_possible_commit_only(self):
        for raw, want in [({"tool_name": "Bash", "tool_input": {"command": "git commit"}}, 2),
                          ({"tool_name": "Bash", "tool_input": {"command": "ls"}}, 0)]:
            with mock.patch("sys.argv", ["hk", "gate"]), mock.patch("sys.stdin", io.StringIO(json.dumps(raw))), \
                    mock.patch.object(hk, "gate", side_effect=RuntimeError("boom")), \
                    mock.patch.dict(os.environ, {"HARNESS_KIT_LOG": os.path.join(self.tmp, "log")}), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(hk.main(), want)

    def test_commits_outside_any_repo_and_other_git_commands_pass(self):
        plain = os.path.join(self.tmp, "plain")
        self.assertEqual(self.bash("git commit -m x", cwd=plain), 0)
        for cmd in ["git status", "git log --oneline", "git diff HEAD", "git push", "git merge main",
                    "echo commit", "ls", "git -C . status"]:
            self.assertEqual(self.bash(cmd), 0, cmd)

    def test_a_bare_cd_means_home(self):
        with mock.patch.dict(os.environ, {"HOME": os.path.join(self.tmp, "plain")}):
            self.assertEqual(self.bash("cd && git commit -m x"), 0)  # home is not a repo
            self.assertEqual(self.bash(f"cd && cd {self.repo} && git commit -m x"), 2)

    def test_the_gate_can_be_switched_off(self):
        with mock.patch.dict(os.environ, {"HARNESS_KIT": "off"}):
            self.assertEqual(self.bash("git commit -m x"), 0)

    # -- the marker and the approve command
    def test_writing_the_marker_from_the_shell_is_blocked(self):
        m = hk.MARKER
        for cmd in [f"echo x > .git/{m}", f"touch .git/{m}", f"cp a .git/{m}", f"cat a | tee .git/{m}",
                    f"python3 -c \"open('.git/{m}','w')\"", f"dd of=.git/{m}", f"grep $(touch {m}) a",
                    f"sed -i s/a/b/ .git/{m}", f"git hash-object -w .git/{m}", f"grep x `touch {m}`",
                    "python3 ~/.claude/hooks/harness-kit.py approve", "python3 harness-kit.py  approve",
                    f"git diff --output=.git/{m}", f"rg --pre=sh {m}", f"git grep -Osh {m}",
                    f"git -c core.pager=sh log {m}", f"grep {m} a >/dev/null/../x", f"grep {m} a >> /dev/null",
                    f"grep {m} a 2>/dev/nullx", f"git grep --open=./p.sh {m}", f"git grep --op=sh {m}",
                    f"git log --outp=x {m}", f"git grep --o\"\"pen=sh {m}", f"cat a >/dev/null\"\"{m}",
                    f"rg --pr sh {m}", f"git grep -iO {m}", f"git grep -nOsh {m}", f"git grep -iOtouch {m}",
                    f"less -o log {m}", f"file -C -m {m}", f"git grep {m}", f"git log -S {m}", f"rg {m}",
                    f"git -C {self.repo} log -- {m}", f"GIT_PAGER=sh cat {m}", f"xargs touch {m}",
                    f"(touch {m})", f"cat a; ( cp a {m} )"]:
            self.assertEqual(self.bash(cmd), 2, cmd)

    def test_reading_or_searching_for_the_marker_name_is_allowed(self):
        m = hk.MARKER
        for cmd in [f"grep -rn {m} .", f"cat .git/{m}", f"ls .git/{m} && wc -l a", f"egrep -l {m} a | head",
                    "python3 ~/.claude/hooks/harness-kit.py status",
                    f"grep -r {m} . 2>/dev/null", f"grep {m} a > /dev/null 2>&1"]:
            self.assertEqual(self.bash(cmd), 0, cmd)

    def test_file_tools_are_blocked_only_on_the_marker_file_itself(self):
        m = hk.MARKER
        for tool, tin in [("Write", {"file_path": f"{self.repo}/.git/{m}", "content": "x"}),
                          ("Edit", {"file_path": f".git/{m}", "old_string": "a", "new_string": "b"}),
                          ("MultiEdit", {"file_path": f"{self.repo}/.git/{m}", "edits": []}),
                          ("NotebookEdit", {"notebook_path": f"/x/{m}", "new_source": ""})]:
            self.assertEqual(self.run_gate(tool, tin), 2, tool)
        link = os.path.join(self.repo, "innocent")
        os.symlink(os.path.join(self.repo, ".git", m), link)
        self.assertEqual(self.run_gate("Write", {"file_path": link, "content": "x"}), 2)
        # A file that only mentions the name, such as this hook or its tests, can be edited.
        self.assertEqual(self.run_gate("Edit", {"file_path": f"{self.repo}/hook.py",
                                                "old_string": f"MARKER = \"{m}\"", "new_string": "x"}), 0)

    def test_unparseable_input_that_may_be_a_commit_is_blocked(self):
        with mock.patch("sys.argv", ["hk", "gate"]), mock.patch("sys.stdin", io.StringIO("{git commit")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hk.main(), 2)


class Status(unittest.TestCase):
    def test_status_shows_both_fingerprints(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", tmp])
        repo = os.path.join(tmp, "r")
        make_repo(repo)
        script = os.path.join(HERE, "..", ".claude", "hooks", "harness-kit.py")
        out = subprocess.run(["python3", script, "status"], cwd=repo, capture_output=True, text=True).stdout
        self.assertTrue(out.startswith("NOT approved"))
        self.assertIn("approved: (none)", out)
        self.assertIn(f"current:  {hk.fingerprint(repo)}", out)


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.cfg = os.path.join(self.tmp, "cfg")
        self.env = {**ENV, "CLAUDE_CONFIG_DIR": self.cfg}

    def install(self, *args):
        r = subprocess.run(["bash", INSTALL, *args], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def backups(self):
        return [os.path.join(d, f) for d, _, fs in os.walk(self.cfg) for f in fs if ".bak-" in f]

    def settings(self):
        with open(os.path.join(self.cfg, "settings.json")) as f:
            return json.load(f)

    def test_global_install_is_idempotent_and_uninstall_removes_it(self):
        os.makedirs(self.cfg)
        with open(os.path.join(self.cfg, "settings.json"), "w") as f:
            json.dump({"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}, f)
        self.install("--global")
        first = self.backups()
        self.install("--global")
        self.assertEqual(self.backups(), first, "a re-run that changes nothing must not add backups")
        s = self.settings()
        self.assertEqual(s["model"], "opus")  # existing values are kept
        self.assertEqual((s["advisorModel"], s["permissions"]["defaultMode"]), ("opus", "auto"))
        self.assertEqual(len(s["hooks"]["PreToolUse"]), 2)
        self.assertEqual(len(s["hooks"]["SubagentStop"]), 1)
        with open(os.path.join(self.cfg, "CLAUDE.md")) as f:
            self.assertEqual(f.read().count("harness-kit:start"), 1)

        self.install("--uninstall", "--global")
        s = self.settings()
        self.assertEqual(list(s["hooks"]), ["Stop"])  # only our hooks are removed
        for p in ("hooks/harness-kit.py", "agents/skeptic.md", "agents/verifier.md", "CLAUDE.md"):
            self.assertFalse(os.path.exists(os.path.join(self.cfg, p)), p)

    def test_project_install_keeps_other_claude_md_text(self):
        repo = os.path.join(self.tmp, "repo")
        make_repo(repo)
        with open(os.path.join(repo, "CLAUDE.md"), "w") as f:
            f.write("# Mine\n")
        self.install(repo)
        self.install(repo)
        claude = os.path.join(repo, ".claude")
        self.assertEqual([f for f in os.listdir(claude) if ".bak-" in f], [], "a file it created is not backed up")
        self.assertEqual(oct(os.stat(os.path.join(claude, "settings.json")).st_mode & 0o777), "0o644")
        with open(os.path.join(claude, "settings.json")) as f:
            self.assertEqual(list(json.load(f)), ["hooks"], "no model or permission keys in a repo")
        # An existing empty settings file keeps its mode and its backup holds the original (empty) content.
        settings = os.path.join(claude, "settings.json")
        open(settings, "w").close()
        os.chmod(settings, 0o640)
        self.install(repo)
        self.assertEqual(oct(os.stat(settings).st_mode & 0o777), "0o640")
        baks = [os.path.join(claude, f) for f in os.listdir(claude) if f.startswith("settings.json.bak-")]
        self.assertEqual([os.path.getsize(b) for b in baks], [0])
        for b in baks:
            os.remove(b)
        with open(os.path.join(repo, "CLAUDE.md")) as f:
            text = f.read()
        self.assertTrue(text.startswith("# Mine\n"))
        self.assertEqual(text.count("harness-kit:start"), 1)
        with open(os.path.join(repo, ".claude", "settings.json")) as f:
            self.assertNotIn("defaultMode", f.read())
        self.install("--uninstall", repo)
        with open(os.path.join(repo, "CLAUDE.md")) as f:
            self.assertEqual(f.read(), "# Mine\n")


if __name__ == "__main__":
    unittest.main()
