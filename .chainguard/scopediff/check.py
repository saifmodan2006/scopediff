"""Compare declared GitHub Actions token write scopes across a Git revision pair."""

import argparse
from dataclasses import dataclass
import json
import os
import re
import subprocess
import sys

import yaml
from yaml.nodes import MappingNode, ScalarNode


WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml\Z")
SCOPE = re.compile(r"[a-z][a-z0-9-]*\Z")
POLICY = ".chainguard/scopediff/allow.json"
IMPLICIT = None
ALL_WRITES = frozenset({"*"})


class InputError(Exception):
    """Input could not be compared reliably."""


@dataclass(frozen=True)
class Permission:
    writes: frozenset[str] | None
    line: int
    source: str


def git(*args):
    result = subprocess.run(["git", *args], capture_output=True, check=False)
    if result.returncode:
        raise InputError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout


def revision(value):
    return git("rev-parse", "--verify", "--end-of-options", value + "^{commit}").decode().strip()


def tree(commit):
    """Read committed blobs without following worktree symlinks."""
    entries = {}
    raw = git("ls-tree", "-rz", commit, "--", ".github/workflows", POLICY)
    for record in raw.split(b"\0"):
        if record:
            meta, name = record.split(b"\t", 1)
            mode, _, blob = meta.decode().split()
            path = name.decode("utf-8")
            if WORKFLOW.fullmatch(path) or path == POLICY:
                entries[path] = (mode, blob)
    return entries


def read_blob(entry):
    mode, blob = entry
    if mode not in {"100644", "100755"}:
        raise InputError("expected a regular file")
    return git("cat-file", "blob", blob).decode("utf-8-sig")


def line(node):
    return node.start_mark.line + 1


def mapping(node):
    if not isinstance(node, MappingNode):
        raise InputError(f"line {line(node)}: expected a YAML mapping")
    fields = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode) or key.value == "<<":
            raise InputError(f"line {line(key)}: expected a plain mapping key without a merge")
        if key.value in fields:
            raise InputError(f"line {line(key)}: duplicate key {key.value!r}")
        fields[key.value] = key, value
    return fields


def permissions(field, source):
    key, node = field
    if isinstance(node, ScalarNode):
        if node.value in {"read-all", "write-all"}:
            writes = ALL_WRITES if node.value == "write-all" else frozenset()
            return Permission(writes, line(key), source)
        raise InputError(f"line {line(node)}: expected read-all, write-all, or a permission map")

    writes = set()
    for scope, (scope_key, level) in mapping(node).items():
        if not SCOPE.fullmatch(scope) or not isinstance(level, ScalarNode) or level.value not in {
            "none", "read", "write"
        }:
            raise InputError(f"line {line(scope_key)}: invalid token scope or access level")
        if level.value == "write":
            writes.add(scope)
    return Permission(frozenset(writes), line(key), source)


def jobs(entry):
    if entry is None:
        return {}
    root = yaml.compose(read_blob(entry), Loader=yaml.BaseLoader)
    if root is None:
        raise InputError("expected a workflow YAML document")
    fields = mapping(root)
    if "jobs" not in fields:
        raise InputError("workflow has no jobs mapping")
    top = permissions(fields["permissions"], "workflow") if "permissions" in fields else None
    result = {}
    for name, (job_key, job) in mapping(fields["jobs"][1]).items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name):
            raise InputError(f"line {line(job_key)}: invalid job ID")
        job_fields = mapping(job)
        if "permissions" in job_fields:
            result[name] = permissions(job_fields["permissions"], "job")
        else:
            result[name] = top or Permission(IMPLICIT, line(job_key), "repository defaults")
    return result


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate allowlist key {key!r}")
        result[key] = value
    return result


def allowances(entry):
    if entry is None:
        return {}
    data = json.loads(read_blob(entry), object_pairs_hook=unique_json_object)
    if not isinstance(data, dict):
        raise InputError("expected an object keyed by workflow path")
    for path, job_rules in data.items():
        if not WORKFLOW.fullmatch(path) or not isinstance(job_rules, dict):
            raise InputError(f"invalid allowlist entry for {path!r}")
        for name, scopes in job_rules.items():
            if not isinstance(scopes, list) or not all(
                isinstance(scope, str) and SCOPE.fullmatch(scope) for scope in scopes
            ):
                raise InputError(f"expected named scopes for {path!r}, job {name!r}")
    return data


def describe(permission):
    if permission is None:
        return "new job"
    if permission.writes is IMPLICIT:
        return "repository defaults"
    if permission.writes == ALL_WRITES:
        return "write-all"
    return ", ".join(sorted(permission.writes)) or "no write scopes"


def findings(before, after, allowed):
    for name, current in sorted(after.items()):
        old = before.get(name)
        if current.writes is IMPLICIT:
            if old is None or old.writes is not IMPLICIT:
                yield current.line, (
                    f"{name}: {describe(old)} -> repository defaults. "
                    "Set explicit permissions on this job or workflow."
                )
            continue
        previous = old.writes if old is not None and old.writes is not IMPLICIT else frozenset()
        if previous == ALL_WRITES:
            continue
        added = current.writes - previous - set(allowed.get(name, []))
        if not added:
            continue
        grant = "write-all" if added == ALL_WRITES else ", ".join(sorted(added))
        yield current.line, (
            f"{name}: {describe(old)} -> {describe(current)} via {current.source} permissions. "
            f"New unapproved write access: {grant}. "
            "Keep only required scopes and put them on the job that needs them."
        )


def escape(text, *, property_value=False):
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        return text.replace(":", "%3A").replace(",", "%2C")
    return text


def report(path, number, message, annotate):
    plain_path = path.replace("\r", "\\r").replace("\n", "\\n")
    plain_message = message.replace("\r", "\\r").replace("\n", "\\n")
    print(f"{plain_path}:{number}: {plain_message}")
    if annotate:
        print(f"::error file={escape(path, property_value=True)},line={number}::{escape(message)}")


def compare(base, head, annotate):
    before, after = tree(revision(base)), tree(revision(head))
    paths = sorted(path for path in after if WORKFLOW.fullmatch(path) and before.get(path) != after[path])
    if not paths:
        print("ScopeDiff passed: no added or modified workflow files.")
        return 0
    try:
        allowed = allowances(before.get(POLICY))
    except (InputError, ValueError) as error:
        raise InputError(f"{POLICY} on the base revision: {error}") from error

    violations = failures = 0
    for path in paths:
        snapshots = []
        for label, entry in (("proposed", after[path]), ("base", before.get(path))):
            try:
                snapshots.append(jobs(entry))
            except (InputError, yaml.YAMLError, UnicodeError) as error:
                mark = getattr(error, "problem_mark", None)
                number = mark.line + 1 if mark and label == "proposed" else 1
                report(path, number, f"Cannot read {label} workflow: {error}", annotate)
                failures += 1
                break
        else:
            new, old = snapshots
            for number, message in findings(old, new, allowed.get(path, {})):
                report(path, number, message, annotate)
                violations += 1
    if failures or violations:
        print(f"ScopeDiff failed: {violations} permission finding(s), {failures} unreadable workflow(s).")
        return 2 if failures else 1
    print(f"ScopeDiff passed: {len(paths)} changed workflow(s), no unapproved write access.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=os.environ.get("CHAINGUARD_BASE_REVISION"))
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--annotations", action="store_true",
                        default="CHAINGUARD_BASE_REVISION" in os.environ)
    args = parser.parse_args()
    if not args.base:
        parser.error("supply --base locally or run on a Chainguard pull request")
    try:
        return compare(args.base, args.head, args.annotations)
    except (InputError, OSError, UnicodeError) as error:
        print(f"ScopeDiff could not compare revisions: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
