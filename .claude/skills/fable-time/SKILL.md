---
name: fable-time
description: Start the deep review of TimeBooks by the timebooks-deep-reviewer agent (Fable). Use whenever the owner says "fable time" (or /fable-time), with or without a scope after it, e.g. "fable time on the receipt printer" or "fable time since 1.9.0".
---

# Fable time: a deep review

The owner said "fable time". Start the **timebooks-deep-reviewer** agent (it runs on Fable) and bring its findings
back. It's the occasional, more detailed set of eyes; the everyday `timebooks-reviewer` stays as it is.

## 1. Work out the scope (don't ask unless it's truly unclear)
**By default, everything the deep review hasn't reviewed yet.** What it has covered is kept in
`.claude/deep-review-log.md` (committed, so cloud sessions see it too): one row per review, newest first, with the
date, the commit it reviewed up to, the scope, and the outcome.
- **No log yet** (the first time): the whole app, every module in `timecard/`, `packaging/` and `tests/`. Tell the
  agent it's a whole-app review and to work through it by risk (money, saving, PIN, Windows, servers, installer
  first), not file by file.
- **A log:** `<last reviewed commit>..HEAD` (the top row's commit), plus uncommitted changes (`git diff`) if any.
  If nothing has changed since, say so and don't start the agent.
- Words after "fable time" narrow or widen it: an area ("the receipt printer", "year end", "the installer"), a
  commit range, a version ("since 1.9.0"), or "everything" (the whole app again). An area review is logged with its
  area; it doesn't move the "reviewed up to" commit for the rest of the app.
- A cloud session's branch the owner just pulled: that branch's commits, if they aren't already covered.

## 2. Start it
- `Agent` with `subagent_type: "timebooks-deep-reviewer"`, in the background, with a prompt that gives:
  - the exact scope (range and/or area) and what changed, in a few lines;
  - anything known that it shouldn't re-report (findings already fixed or left by the owner);
  - anything from the field to look into (an error the owner saw, a Claude Doc or problem report).
- Tell the owner in one line what's being reviewed and that it runs in the background. A deep review takes a while.
- Don't start the everyday reviewer as well unless this is part of a release (the release manager does both).

## 3. When it reports
- Relay it in plain words, most serious first:
  - must-fix: what goes wrong for the owner, and the fix;
  - should-fix and later: one line each;
  - "to check by hand" on the shop or home PC: as a short list the owner can do.
- Offer to fix the must-fix items (each with its test). Don't fix without the owner's yes unless they asked for
  that with "fable time".
- If it's part of a release, it reports to the release manager (`timebooks-release`): its must-fix items gate the
  push.
- **Log it** in `.claude/deep-review-log.md`: add a row at the top with the date, the commit it reviewed up to
  (HEAD when it started), the scope ("whole app", "<range>", or "area: <name>"), and the outcome in a few words
  (e.g. "2 must-fix, fixed in abc1234; 3 later"). Commit the log with the fixes (or on its own). A review that was
  stopped or failed isn't logged, so the next "fable time" covers it again.
- Details go in `notes/where-weve-been.md` (private): the findings and what was done about each.
