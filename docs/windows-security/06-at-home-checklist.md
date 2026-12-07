# 06: At-home checklist (Komashi PC)

## A. See what flags today (~20 min, no changes)
- [x] `git fetch` and check out branch `claude/komashi-pc-vscode-visibility-ivzjjm` to get these notes.
- [x] Take `release-builds\1.8.1\TimeBooks-Setup.exe`.
- [x] Defender scan: `& "C:\Program Files\Windows Defender\MpCmdRun.exe" -Scan -ScanType 3 -File "<full path>"`
      and write down any detection name: **none** (2026-12-06, signatures 1.463.635.0)
- [x] Windows Security > Protection history: anything about TimeBooks? **Nothing.**
- [ ] Add Mark of the Web (see 01) to a **copy** and double-click it: SmartScreen box? `yes / no`
- [x] Smart App Control state (Windows Security > App & browser control): **Off** on the dev PC
- [ ] Optional: VirusTotal upload of Setup.exe. Vendors flagging it: `____________`

## B. Start the certificate (it takes days)
- [ ] Decide individual vs business, and the publisher name (02).
- [ ] Check Azure Artifact Signing eligibility. If eligible, create the account and start identity validation.
      Otherwise buy an OV certificate with cloud signing (02).
- [ ] Install the Windows SDK signing tools (`signtool.exe`).

## C. Free build fixes (one session with Claude Code on the PC)
Checked 2026-12-06 on the dev PC with a fresh build: 489 tests pass, Defender finds nothing in the new Setup.exe or app
folder, and install / update / uninstall were run in a sandbox folder (the real install was left alone).
Already coded on this branch: version info, `--noupx`, shortcuts without PowerShell, uninstall without a batch file.
Check them on Windows:
- [x] `.venv\Scripts\python tests\run.py --all`: everything passes, including the Windows-only tests in
      `tests\test_installer_uninstall.py` that make real shortcuts.
- [x] Build, then right-click `dist\TimeBooks-Setup.exe` > Properties > Details: shows TimeBooks, 1.8.1.
- [x] Install with both shortcuts: Start Menu and Desktop shortcuts point at TimeBooks.exe with its icon
      (double-clicking them is still to try).
- [x] Update over it (shortcut choices kept; the app restarts).
- [x] Uninstall from Settings > Apps: the folder `%LOCALAPPDATA%\Programs\TimeBooks` is gone after a few seconds;
      shortcuts and the Apps entry are gone; workbooks untouched.
- [x] Uninstall with TimeBooks still open: what happens? **The shortcuts and Apps entry go, but the whole program
      folder stays (50 files), and Setup still says "TimeBooks was removed." To fix: ask to close TimeBooks first.**
- [ ] Install VS Build Tools and rebuild the PyInstaller bootloader (03, item 3).
- [ ] Rebuild and repeat part A. Compare the results.

## D. When the certificate arrives
- [ ] Ask Claude to: add the signing step to `build.py` and the release skill (02).
- [ ] Build, `signtool verify /pa` both EXEs, and check the publisher name in Properties.
- [ ] Repeat part A on the signed build.
- [ ] If Defender still flags it: submit it to Microsoft (03).

## E. Time clock
- [ ] Start the time clock and note the firewall prompt wording. Allow on Private networks. Check that a phone
      connects.
- [ ] Ask Claude to add the in-app hint (05).

## Connecting this cloud session to the PC (optional)
Claude desktop app > Settings > Claude Code > Remote Control: turn it on, add the Timebooks folder, keep the app
open. Or just run Claude Code in VS Code on the PC.
