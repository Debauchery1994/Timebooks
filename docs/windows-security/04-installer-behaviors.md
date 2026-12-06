# 04: Installer behaviors that look suspicious

File: `packaging/installer.py`. Behavior monitoring scores these actions; together, from an unsigned onefile EXE,
they add up.

| Line(s) | What it does | Why it looks bad | Fix |
|---|---|---|---|
| `_ps()` / `make_shortcut()` (~64–75) | Runs `powershell -NoProfile -NonInteractive -Command …` with no window to make `.lnk` shortcuts | "Unsigned EXE spawns hidden PowerShell" is one of the most common malware patterns | Make shortcuts through the Windows Shell COM interface (`IShellLinkW` + `IPersistFile`) directly from Python. Either `pywin32` (`win32com.client.Dispatch("WScript.Shell")`, a new dependency) or `comtypes`, or plain `ctypes` (no new dependency, more code). |
| `uninstall()` (~113–125) | Writes `%TEMP%\timebooks_cleanup.cmd` that waits with `ping`, `rmdir /s /q`s the install folder, then deletes itself; launched detached with no window | Self-deleting batch file plus `ping` delay is a textbook dropper or cleanup pattern | Copy `Uninstall.exe` to `%TEMP%`, rerun it from there with `--uninstall-from <dir>`, delete the install folder normally, and leave the temp copy for Windows' temp cleanup. Or schedule the temp copy's removal at next reboot (`MoveFileExW(..., MOVEFILE_DELAY_UNTIL_REBOOT)`; check whether it works without admin). |
| `install()` (~87) | `shutil.copy2(sys.executable, INSTALL_DIR / "Uninstall.exe")` | Copying itself is a persistence or spreading signal | Fine once signed. With Inno Setup (03, option b) it goes away. |
| `install()` (~96–109) | Writes `HKCU\...\Uninstall\TimeBooks` | Normal for installers; low risk | Keep it. Add a `Publisher` value that matches the signing certificate name. |
| `update()` / `update_gui()` | Waits for the app to exit, then replaces its files and restarts it | Replacing another EXE's files plus relaunching it is a heuristic signal | Fine once signed; keep the same publisher on both EXEs. |
| `removable_drives()` / portable install | Lists removable drives and writes an EXE to them | "Copies EXE to USB" is a worm signal | Only on the user's explicit choice (it already is); signing covers it. |

## Order
1. ~~Replace PowerShell shortcuts~~ **done**: `make_shortcut()` calls Windows' ShellLink object through `ctypes`.
   This also fixes a path with a curly ’ breaking the old PowerShell string.
2. ~~Replace the cleanup batch file~~ **done**: when run from the install folder, `uninstall()` copies itself to
   `%TEMP%\TimeBooks-uninstall-*\` and starts it with `--finish-uninstall --wait-pid N`. That copy waits, then
   removes **only** `INSTALL_DIR`. The copy is left in %TEMP% (as NSIS uninstallers do) and cleared by the next
   uninstall or Windows' temp cleanup.
3. Set `PUBLISHER` (currently "TimeBooks") to the signing certificate's name once it's known.

## Tests to keep passing
- Install, upgrade (shortcut choices kept), portable install, update-in-place, uninstall (folder gone, Settings >
  Apps entry gone, shortcuts gone, workbooks untouched).
- The UI checker agent can drive the Setup dialogs; the Windows-only parts (`winreg`, shortcuts) must be checked on
  the PC.
