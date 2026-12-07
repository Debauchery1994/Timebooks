---
name: fable-time
description: Start the deep review of TimeBooks by the timebooks-deep-reviewer agent (Fable). Use whenever the owner says "fable time" (or /fable-time), with or without a scope after it, e.g. "fable time on the receipt printer" or "fable time since 1.9.0".
---

# Fable time: a deep review

The owner said "fable time". Start the **timebooks-deep-reviewer** agent (it runs on Fable) and bring its findings
back. It's the occasional, more detailed set of eyes; the everyday `timebooks-reviewer` stays as it is.

## 1. Work out the scope (don't ask unless it's truly unclear)
- Words after "fable time" name it: an area ("the receipt printer", "year end", "the installer"), a commit range,
  a version ("since 1.9.0"), or "everything".
- No words: the commits since the last release tag: `git describe --tags --abbrev=0`, then `<tag>..HEAD`. If
  there are none, review the last release itself (`<previous tag>..<tag>`).
- A cloud session's branch the owner just pulled: that branch's range.
- Uncommitted changes count too: say so in the prompt, and tell the agent to look at `git diff` as well.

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
- Record the outcome in `notes/where-weve-been.md` (private): date, scope, findings and what was done.
