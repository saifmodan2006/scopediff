# ScopeDiff submission draft

**Track** · Secure Your Project with Checks

## Project description

ScopeDiff catches GitHub Actions token write-access increases on a pull request. It compares the base and proposed merge at the job level, so reviewers see which jobs are affected by a workflow-wide change and where that access came from. Each finding points to the permission in the workflow file. Teams can copy the Check into an existing repo without adding credentials or granting it network access.

## Best save

The example is seeded. An update to a docs preview accidentally changes the workflow's token from `contents: read` to `contents: write`. Two jobs inherit the change. ScopeDiff reports both at the workflow permission block. The follow-up commit restores read-only access and keeps the preview update, so the same pull request passes with the Check itself intact.

Local replay verified exit codes **1 → 0** in the demo repository. A second repository copied in the Check and got the expected failure for a job-only package write grant. The signed Linux `chainctl` release validated the YAML, and the suite passed in a Wolfi container with network access disabled.

## Links for the event form

- **Repository** · Public GitHub URL pending publication.
- **Best save** · Hosted PR URL pending. Use the prepared `demo/best-save-fail` and `demo/best-save-fix` refs to show the failed and passing commits on the same PR during the event.
- **Demo** · [Narrated walkthrough](scopediff-walkthrough.mp4). After the hosted PR runs, add its result to the demo and verify the video URL opens in a private browser session.

## Draft feedback for Chainguard

The documented base SHA and local Git history make this a good fit for a Check with no network access. The annotation format lets the Check point directly to the YAML that grants access. The offline validator caught an unexpected script inside the config directory, so we moved supporting code to a separate directory and validated again. Hosted run feedback is pending.
