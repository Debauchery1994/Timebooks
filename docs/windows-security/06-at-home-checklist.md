# 06: At-home checklist (Komashi PC)

## A. See what flags today (~20 min, no changes)
- [ ] `git fetch` and check out branch `claude/komashi-pc-vscode-visibility-ivzjjm` to get these notes.
- [ ] Take `release-builds\1.8.1\TimeBooks-Setup.exe`.
- [ ] Defender scan: `& "C:\Program Files\Windows Defender\MpCmdRun.exe" -Scan -ScanType 3 -File "<full path>"`
      and write down any detection name: `____________`
- [ ] Windows Security > Protection history: anything about TimeBooks? Detection names: `____________`
- [ ] Add Mark of the Web (see 01) to a **copy** and double-click it: SmartScreen box? `yes / no`
- [ ] Smart App Control state (Windows Security > App & browser control): `On / Evaluation / Off`
- [ ] Optional: VirusTotal upload of Setup.exe. Vendors flagging it: `____________`

## B. Start the certificate (it takes days)
- [ ] Decide individual vs business, and the publisher name (02).
- [ ] Check Azure Artifact Signing eligibility. If eligible, create the account and start identity validation.
      Otherwise buy an OV certificate with cloud signing (02).
- [ ] Install the Windows SDK signing tools (`signtool.exe`).

## C. Free build fixes (one session with Claude Code on the PC)
Already coded on this branch: version info, `--noupx`, shortcuts without PowerShell, uninstall without a batch file.
Check them on Windows:
- [ ] `.venv\Scripts\python tests\run.py --all`: everything passes, including the Windows-only tests in
      `tests\test_installer_uninstall.py` that make real shortcuts.
- [ ] Build, then right-click `dist\TimeBooks-Setup.exe` > Properties > Details: shows TimeBooks, 1.8.1.
- [ ] Install with both shortcuts: Start Menu and Desktop shortcuts start the app and have the right icon.
- [ ] Update over it (shortcut choices kept).
- [ ] Uninstall from Settings > Apps: the folder `%LOCALAPPDATA%\Programs\TimeBooks` is gone after a few seconds;
      shortcuts and the Apps entry are gone; workbooks untouched.
- [ ] Uninstall with TimeBooks still open: what happens? (The folder may stay because the files are in use.)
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
