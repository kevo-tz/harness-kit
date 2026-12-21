# harness-kit

A multi-model harness for [Claude Code](https://claude.com/claude-code): Sonnet does the work, an Opus advisor weighs in on hard calls, a Haiku **verifier** runs tests, and an Opus **skeptic** must approve every commit.

## How the commit gate works

1. Before `git commit`, the main session runs the verifier, then the skeptic on the full pending change.
2. The skeptic fingerprints the change first, attacks it, and ends with `VERDICT: approved | rejected` plus the fingerprint it reviewed.
3. A `SubagentStop` hook records approval only if the verdict is `approved`, there are no `[blocker]`/`[major]` findings, and the fingerprint still matches the working tree.
4. A `PreToolUse` hook blocks `git commit` and `git commit-tree` (including `sh -c "…"`, `git -C`, `cd DIR &&`, aliases) unless the current change is approved, and blocks the agent from writing the approval itself.

When the hook cannot tell which repo a commit would land in, it blocks. That covers `cd "$VAR"`, `cd -`, `cd $(…)`, `--git-dir`, `--work-tree`, `GIT_DIR=`, `GIT_WORK_TREE=` and folders that don't exist yet. One cost: creating a repo and committing to it in the same command is blocked, so split it into two commands.

The marker guard only stops writes to the marker file. File tools are blocked when their target path (or the file a symlink points to) is the marker. A shell command that names the marker is allowed only if every part of it is `grep`, `egrep`, `fgrep`, `cat`, `head`, `tail`, `ls`, `wc`, `stat` or `echo`, with no redirect (other than to `/dev/null`) and no `$( )`. `git`, `rg`, `less` and `file` are left out on purpose, because each one has an option that runs a program or writes a file. That way the hook's own source, tests and docs can still be edited and searched. The guard is best effort, as before: a script that builds the name from pieces gets past it, which is why the README calls this a guardrail, not a security boundary.

The fingerprint is `HEAD` + the tree `git add -A` would produce, so staging doesn't void approval but any edit, new file or commit does. The marker lives in `.git/`, so it is never committed.

A session may be started in a folder that holds several repos (for example `~/Work`). The hook then finds the repo whose current fingerprint equals the one the skeptic reviewed, looking in the session folder and one or two levels below it. If none of those repos is at the reviewed `HEAD`, it also checks the linked worktrees of those repos and the repos beside the session's own repo (`~/Work/b` when the session is in `~/Work/a`). Approval still lands only on the repo whose `HEAD` and tree both match exactly what was reviewed.

Tests: `python3 -m unittest discover -s tests -v`.

This is a guardrail against an agent skipping steps, not a security boundary.

## Install

Requires `git`, `jq`, `python3`.

```sh
./install.sh --global              # ~/.claude: every project
./install.sh /path/to/repo         # one repo's .claude/
./install.sh --uninstall --global  # or --uninstall /path/to/repo
```

The installer is idempotent. It backs up a file only when it is about to change it, so a re-run that changes nothing leaves no `.bak-*` files. Globally it sets, only if unset: `model: sonnet`, `advisorModel: opus`, `permissions.defaultMode: auto`. A per-repo install sets none of them. Repo settings override the user's own, so they would change the model for everyone who opens the repo. It writes only the hooks. Older per-repo installs set `model` and `advisorModel`; a re-run leaves those keys alone, so remove them by hand if you don't want them.

## Day to day

```sh
HARNESS_KIT=off claude                              # disable the gate for one session
python3 ~/.claude/hooks/harness-kit.py status       # approved? shows current and approved fingerprints
python3 ~/.claude/hooks/harness-kit.py approve      # human override, from your own terminal
```

The `record` hook re-reads a skeptic transcript that has no `VERDICT` line yet for up to `HARNESS_KIT_RECORD_WAIT` seconds (default 10, at most 50), because Claude Code can run SubagentStop before the final report is written. A skeptic run that never reports (an API error, for example) therefore holds the session for that long before recording nothing.

Not gated: `merge`, `rebase`, `cherry-pick`, `revert`, `am` (they replay existing commits or patches rather than new working-tree changes).
