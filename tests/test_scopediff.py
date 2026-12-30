"""Run ScopeDiff against real Git revisions in an independent repository."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


CHECK = Path(__file__).resolve().parents[1] / ".chainguard" / "scopediff" / "check.py"
WORKFLOW = ".github/workflows/docs.yml"
ALLOW = ".chainguard/scopediff/allow.json"
BASE = """name: Docs validation
on: workflow_dispatch
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - run: echo "Check links"
  preview:
    runs-on: ubuntu-latest
    steps:
      - run: echo "Render preview"
"""


class Repository:
    def __init__(self, root):
        self.root = Path(root)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "ScopeDiff test")
        self.git("config", "user.email", "scopediff-test@example.invalid")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def commit(self, message, changes):
        for name, content in changes.items():
            file = self.root / name
            if content is None:
                file.unlink()
            else:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def compare(self, base, *, chainguard=False):
        env = os.environ.copy()
        env.pop("CHAINGUARD_BASE_REVISION", None)
        if chainguard:
            env["CHAINGUARD_BASE_REVISION"] = base
        return subprocess.run(
            [sys.executable, str(CHECK), *([] if chainguard else ["--base", base])],
            cwd=self.root, env=env, text=True, capture_output=True, check=False,
        )


class ScopeDiffTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Repository(directory.name)
        self.base = self.repo.commit("base", {WORKFLOW: BASE})

    def check(self, expected, *messages, base=None, chainguard=False):
        result = self.repo.compare(base or self.base, chainguard=chainguard)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, expected, output)
        for message in messages:
            self.assertIn(message, output)
        return output

    def test_workflow_write_blocks_every_inheriting_job_then_same_branch_passes(self):
        changed = BASE.replace("contents: read", "contents: write")
        self.repo.commit("accidental permission change", {WORKFLOW: changed})
        output = self.check(1, f"{WORKFLOW}:3:", "lint:", "preview:", "via workflow",
                            f"::error file={WORKFLOW},line=3::", chainguard=True)
        self.assertEqual(output.count("New unapproved write access: contents"), 4)
        self.repo.commit("restore least privilege", {
            WORKFLOW: BASE.replace("Render preview", "Render preview assets"),
        })
        self.check(0, "1 changed workflow(s)", chainguard=True)

    def test_job_permissions_override_workflow(self):
        changed = BASE.replace("contents: read", "contents: write").replace(
            "  lint:\n", "  lint:\n    permissions: {}\n",
        )
        self.repo.commit("widen workflow with one job override", {WORKFLOW: changed})
        self.assertNotIn("lint:", self.check(1, "preview:"))

    def test_explicit_permission_map_does_not_inherit_other_writes(self):
        start = BASE.replace("contents: read", "contents: write")
        base = self.repo.commit("existing workflow write", {WORKFLOW: start})
        self.repo.commit("drop write for lint", {
            WORKFLOW: start.replace("  lint:\n", "  lint:\n    permissions: {issues: read}\n"),
        })
        self.check(0, "1 changed workflow(s)", base=base)

    def test_job_only_write_has_job_line(self):
        self.repo.commit("new OIDC permission on preview", {
            WORKFLOW: BASE.replace("  preview:\n", "  preview:\n    permissions: {id-token: write}\n"),
        })
        self.check(1, f"{WORKFLOW}:11: preview:", "id-token", "via job")

    def test_wildcard_grant_is_blocked(self):
        self.repo.commit("broad token", {
            WORKFLOW: BASE.replace("permissions:\n  contents: read", "permissions: write-all"),
        })
        self.check(1, "New unapproved write access: write-all")

    def test_legacy_write_all_can_be_reduced(self):
        base = self.repo.commit("historical token", {
            WORKFLOW: BASE.replace("permissions:\n  contents: read", "permissions: write-all"),
        })
        self.repo.commit("explicit minimum", {WORKFLOW: BASE.replace("contents: read", "issues: write")})
        self.check(0, base=base)

    def test_permission_removed_to_unknown_default(self):
        self.repo.commit("remove explicit policy", {
            WORKFLOW: BASE.replace("permissions:\n  contents: read\n", ""),
        })
        self.check(1, "repository defaults", "Set explicit permissions")

    def test_unchanged_legacy_defaults_allow_normal_workflow_edits(self):
        legacy = BASE.replace("permissions:\n  contents: read\n", "")
        base = self.repo.commit("historical defaults", {WORKFLOW: legacy})
        self.repo.commit("update command only", {WORKFLOW: legacy.replace("Check links", "Check docs")})
        self.check(0, base=base)

    def test_new_job_on_legacy_defaults_needs_explicit_permissions(self):
        legacy = BASE.replace("permissions:\n  contents: read\n", "")
        base = self.repo.commit("historical defaults", {WORKFLOW: legacy})
        self.repo.commit("add job", {WORKFLOW: legacy + "  added: {runs-on: ubuntu-latest}\n"})
        self.assertNotIn("preview:", self.check(1, "added: new job -> repository defaults", base=base))

    def test_new_read_only_workflow_and_deleted_workflow_pass(self):
        self.repo.commit("replace workflow with read-only equivalent", {
            WORKFLOW: None, ".github/workflows/new.yaml": BASE,
        })
        self.check(0, "1 changed workflow(s)")

    def test_only_approved_job_passes_and_same_pr_allowlist_is_ignored(self):
        policy = '{"' + WORKFLOW + '":{"preview":["contents"]}}'
        approved = self.repo.commit("reviewed grant", {ALLOW: policy})
        only_preview = BASE.replace("  preview:\n", "  preview:\n    permissions: {contents: write}\n")
        self.repo.commit("preview gets reviewed grant", {WORKFLOW: only_preview})
        self.check(0, base=approved)
        self.check(1, "preview:", base=self.base)
        self.repo.commit("try granting both by updating the policy", {
            WORKFLOW: BASE.replace("contents: read", "contents: write"),
            ALLOW: '{"' + WORKFLOW + '":{"lint":["contents"],"preview":["contents"]}}',
        })
        output = self.check(1, "lint:", base=approved)
        self.assertNotIn("preview:", output)

    def test_malformed_workflow_fails_distinctly(self):
        self.repo.commit("duplicate permissions", {
            WORKFLOW: BASE.replace("permissions:\n", "permissions: {}\npermissions:\n"),
        })
        self.check(2, "duplicate key", "unreadable workflow(s)")

    def test_unrelated_changes_pass(self):
        self.repo.commit("docs update", {"README.md": "New docs."})
        self.check(0, "no added or modified workflow files")

    def test_compares_proposed_merge_to_the_current_base_revision(self):
        self.repo.git("checkout", "-qb", "feature")
        self.repo.commit("propose write", {WORKFLOW: BASE.replace("contents: read", "contents: write")})
        self.repo.git("checkout", "-q", "main")
        current_base = self.repo.commit("update main independently", {"README.md": "New docs."})
        self.repo.git("merge", "--no-ff", "-qm", "synthesize presubmit merge", "feature")
        self.check(1, "New unapproved write access: contents", base=current_base, chainguard=True)


if __name__ == "__main__":
    unittest.main()
