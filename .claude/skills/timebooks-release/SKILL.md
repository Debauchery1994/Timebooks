---
name: timebooks-release
description: Release TimeBooks - version bump, release notes, installer build and check, push and tag, then roadmap, private notes and memory. Use when the owner asks to release, publish, ship or "prepare for release", or names a version (1.8.1, 1.9.0). Asks before pushing.
---

# Releasing TimeBooks

**Every push of a release to GitHub goes through this skill** (owner's rule, 2026-12-06): no tag or release push
any other way. This skill owns the gate below; nothing is pushed until every box in it is ticked.

The owner is the only one who installs TimeBooks; they publish the GitHub release page themselves (`gh` isn't on
the PC). Tags have no "v" (`1.8.0`). Releases go from `main`.

## 1. The gate (all of it, every release)
- [ ] **Review:** the **timebooks-reviewer** agent has reviewed exactly `<last tag>..HEAD` (start it in the
      background with that range). It reports to this skill: every finding is either fixed (a commit, with a test
      that fails without the fix where the code can be tested without a window) or the owner has said in so many
      words to leave it. Write the outcome down (step 5). New commits after the review? Review those too.
- [ ] **Deep review (some releases):** for a minor release (X.Y.0), a large batch of work (a cloud session's
      branch), a field problem whose cause isn't clear, or when the owner asks, also start
      **timebooks-deep-reviewer** (Fable) on the same range, in the background beside timebooks-reviewer. Its must-fix
      findings gate the push the same way; its "to check by hand" list goes to the owner. Patch releases don't need it
      unless the owner asks.
- [ ] **Screens:** anything on screen that changed was checked with **timebooks-ui-checker** (100% and 200% text).
- [ ] **Commits:** `git status` clean; every change is committed; `git log <last tag>..HEAD --oneline` is the release.
- [ ] **Tests:** `.venv\Scripts\python tests\run.py --all`, all pass, no warnings.
- [ ] **Version:** patch (1.8.1) for fixes only, minor (1.9.0) for new features. Ask if unclear.

If any box can't be ticked, stop and tell the owner which one and why; don't push.

## 2. Version and words
- `timecard/__init__.py`: `__version__ = "X.Y.Z"`.
- `docs/ROADMAP.md` (public): move the release into **Released** (one row, plain words, bold the headline features);
  take its items out of **Coming next**.
- `notes/release-X.Y.Z.md`: copy the shape of the last one (`# TimeBooks X.Y.Z`, the install line, `## New`,
  `## Changed`, `## Fixed`). Written for the shop owner, not a programmer: what they can do now and where it is
  (**Tab → Button…**), no file or function names, no commit ids.
- Public words (roadmap, release notes) NEVER mention the app's old name, "formerly", or a rename.
- No "older versions can't open this" warnings: the owner is the only installer (skip compatibility notes unless
  the workbook schema version went up, and then one plain sentence).
- Commit: `Version X.Y.Z; roadmap lists X.Y as released`.

## 3. Build and check the installer
- `.venv\Scripts\python packaging\build.py > build.log 2>&1` (run in the background; a couple of minutes). It must end
  with `Built ...\dist\TimeBooks-Setup.exe`.
- Every new module is in the bundle: `grep -l "timecard.<module>" build\TimeBooks\Analysis-00.toc` for each module
  added since the last tag (`git diff --name-only --diff-filter=A <last tag>..HEAD -- timecard`).
- The version was bumped BEFORE the build started.
- Copy to `release-builds\X.Y.Z\TimeBooks-Setup.exe`. Don't install or run it on this PC unless asked; a
  test-launched TimeBooks is stopped by its process ID, never by name.

## 4. Push (ask first)
- Say what will be pushed (commits, tag) and wait for the owner's yes, unless they already said "push" for this
  release.
- `git fetch origin`; main must be a fast-forward. `git tag X.Y.Z`, `git push origin main`, `git push origin X.Y.Z`.

## 5. Tell and record
- Owner's to-do, in the reply: create the GitHub release for tag `X.Y.Z`, attach
  `release-builds\X.Y.Z\TimeBooks-Setup.exe`, paste `notes/release-X.Y.Z.md`; then install / update the shop PC and
  any checks only the shop can do.
- `notes/where-weve-been.md` (private, git-ignored): a dated entry at the top with the commits, what was checked,
  the installer path, "PUSHED <date>: origin/main = <sha>, tag X.Y.Z", and the owner's open items as `- [ ]`.
- Memory: update the release-status memory (`priority-vendor-checks-fix.md`) and its line in `MEMORY.md`.
- If the release came from an owner's Claude Doc (a plan or field write-up), update that doc's status lines too.
