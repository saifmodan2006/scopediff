# ScopeDiff

**See which GitHub Actions jobs gain write access before a pull request merges.**

Changing a workflow-level permission can silently widen the token for every job that inherits it. ScopeDiff compares the base branch with the proposed merge, resolves workflow and job permissions, and reports each affected job at the YAML line responsible. It runs in Chainguard Checks without network access, credentials, or a separate GitHub Actions workflow.

**Checkmate track:** Secure Your Project with Checks.

## Install in your repo

1. Copy this repo's `.chainguard` directory into your repository. If you already have `.chainguard/ci.yaml`, save ScopeDiff's YAML beside it as `.chainguard/scopediff.yaml` and copy the `scopediff/` subdirectory. If you use the `.chainguard/ci/` directory layout, copy the script to `.chainguard/scopediff/` and add the `scopediff` check to a file under `.chainguard/ci/` with an environment that provides the three listed packages.
2. Run `chainctl develop init` in your repo and grant the Chainguard GitHub App access. Run `chainctl checks validate .` to validate the configuration.
3. Push the files and open a pull request. Open **Chainguard Checks (presubmit)** to find the `scopediff` result. To enforce it before merge, require that presubmit status on the default branch and protect changes to the Check and its policy with maintainer review.

ScopeDiff needs no project-specific configuration. Chainguard provides the base SHA and Git history, and the Check compares that base against the synthetic merge commit in `HEAD`. Its declared packages are Git, Python and PyYAML. [Chainguard configuration reference](https://www.chainguard.dev/docs/chainguard/checks/configuration)

## What it reports

| Change in a proposed workflow | Result |
| --- | --- |
| Add a named write grant, including `id-token: write` | Flags each job that gains it unless that exact grant was approved in the base branch. |
| Change to `write-all` | Flags the broad grant for jobs that did not already have it. |
| Remove an explicit permission policy, or add a job with no explicit policy | Asks for explicit permissions. Repository defaults cannot be determined from the workflow. |
| Narrow permissions, keep a job's existing grants, or change only read scopes | Passes. |
| Change no surviving workflow file | Passes immediately. |

A job-level permissions block replaces its workflow-level permissions. Existing jobs that already use repository defaults can still receive unrelated workflow edits. New or renamed jobs are reviewed as new jobs. The comparison covers declared `GITHUB_TOKEN` permissions in direct `.github/workflows/*.yml` and `.yaml` files. GitHub can further restrict the token at runtime. ScopeDiff does not inspect organization settings, third-party tokens, reusable-workflow internals, or action code. It reports write access intentionally, so a new read grant is outside its scope. [GitHub Actions permission rules](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions)

### When a job genuinely needs write access

Keep the grant at job level. To approve a deliberate grant, have a maintainer review and merge an exact allowlist entry at `.chainguard/scopediff/allow.json` before proposing the grant:

```json
{
  ".github/workflows/release.yml": {
    "publish": ["packages"]
  }
}
```

ScopeDiff reads the allowlist from the base commit, so a PR cannot approve its own grant by adding both changes together. Only named scopes are supported. Remove entries when they are no longer needed.

## Reproduce the demo

[Watch the narrated walkthrough](demo/scopediff-walkthrough.mp4) or replay the underlying commits locally:

```sh
python -m pip install -r requirements-dev.txt
python demo/replay.py
python -m unittest discover -s tests -v
```

The replay uses disposable Git repositories. Its first commit deliberately changes a docs workflow's `contents: read` to `contents: write`. ScopeDiff flags both inheriting jobs. A second commit on the same branch restores read access and keeps the intended preview change. A separate repository copies in the Check and verifies that a job-level package grant is reported there too. The sample workflows are manual, echo-only fixtures. No credentials or elevated workflow jobs are run.

For committed revisions in any local repository, run:

```sh
python .chainguard/scopediff/check.py --base <base-sha> --head <head-sha>
```

Exit codes are `0` for pass, `1` for an unapproved permission change, and `2` when the comparison cannot be completed reliably.

## License

[MIT](LICENSE)
