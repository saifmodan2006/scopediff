"""Replay a seeded best save and a clean install in disposable Git repositories."""

from pathlib import Path
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

import yaml


SOURCE = Path(__file__).resolve().parents[1]
WORKFLOW = ".github/workflows/docs.yml"
BASE = """name: Docs preview
on: workflow_dispatch
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - run: echo "Check documentation links"
  preview:
    runs-on: ubuntu-latest
    steps:
      - run: echo "Render documentation preview"
"""


def run(root, *args, **kwargs):
    return subprocess.run(args, cwd=root, text=True, capture_output=True, check=True, **kwargs).stdout.strip()


def prepare(root):
    shutil.copytree(SOURCE / ".chainguard", root / ".chainguard",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SOURCE / "scopediff", root / "scopediff",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (root / ".github/workflows").mkdir(parents=True)
    run(root, "git", "init", "-q", "-b", "main")
    run(root, "git", "config", "user.name", "ScopeDiff demo")
    run(root, "git", "config", "user.email", "scopediff-demo@example.invalid")
    run(root, "git", "config", "core.autocrlf", "false")


def commit(root, message, workflow):
    (root / WORKFLOW).write_text(workflow, encoding="utf-8")
    run(root, "git", "add", "-A")
    run(root, "git", "commit", "-qm", message)
    return run(root, "git", "rev-parse", "HEAD")


def compare(root, base, title, expected):
    config = yaml.safe_load((root / ".chainguard/ci.yaml").read_text(encoding="utf-8"))
    _, *command = shlex.split(config["checks"]["scopediff"]["cmd"])
    env = dict(os.environ, CHAINGUARD_BASE_REVISION=base)
    result = subprocess.run([sys.executable, *command], cwd=root, env=env, check=False,
                            capture_output=True, text=True)
    print(f"\n{title}\n{result.stdout.strip()}\nExit: {result.returncode}", flush=True)
    if result.returncode != expected:
        raise RuntimeError(f"Expected exit {expected}. {result.stderr}")


def main():
    with tempfile.TemporaryDirectory(prefix="scopediff-demo-") as directory:
        root = Path(directory)
        first, second = root / "docs-product", root / "another-project"
        for repository in (first, second):
            repository.mkdir()
            prepare(repository)

        base = commit(first, "Base workflow with read-only permissions", BASE)
        run(first, "git", "checkout", "-qb", "docs-preview")
        improved = BASE.replace("Render documentation preview", "Render versioned documentation preview")
        commit(first, "Improve preview with an accidental broad grant",
               improved.replace("contents: read", "contents: write"))
        compare(first, base, "1. FIRST PUSH / docs-preview", 1)
        commit(first, "Restore read-only permissions and keep the preview change", improved)
        compare(first, base, "2. SECOND PUSH / docs-preview", 0)

        unrelated = """name: Mobile assets
on: workflow_dispatch
permissions: {}
jobs:
  images:
    runs-on: ubuntu-latest
    steps:
      - run: echo "Build application assets"
"""
        base = commit(second, "Independent project", unrelated)
        commit(second, "Propose an unnecessary grant", unrelated.replace(
            "  images:\n", "  images:\n    permissions: {packages: write}\n"))
        compare(second, base, "3. PORTABILITY / independent repository", 1)


if __name__ == "__main__":
    main()
