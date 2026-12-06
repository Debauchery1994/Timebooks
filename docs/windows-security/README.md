# Getting Windows to stop flagging TimeBooks

Prepared 2026-12-06 to work through at home on the Windows PC.

**Done in code (2026-12-06, not yet tried on Windows):** shortcuts without PowerShell, uninstall without the
self-deleting batch file, a version-info resource on both EXEs, and `--noupx`. See 03 and 04. The rest is still
to do.

## What Windows does today, and why

| What you see | Where it comes from | Main fix |
|---|---|---|
| Blue "Windows protected your PC" box on `TimeBooks-Setup.exe` | **SmartScreen**: the file is unsigned and has no download reputation | Code-sign it (02) |
| Setup.exe or TimeBooks.exe deleted or quarantined, "Trojan:Win32/Wacatac" or a similar name | **Defender antivirus** heuristics on PyInstaller files | Sign, change how it's built, report false positives (03) |
| "Smart App Control blocked an app" (Windows 11), with no "Run anyway" | **Smart App Control** blocks unsigned apps that have no reputation | Code-sign it (02) |
| "Windows Defender Firewall has blocked some features" when the time clock starts | **Firewall**: the phone clock-in page listens on the network | Expected; guide the user (05) |
| Behavior alerts at install or uninstall | Setup runs PowerShell, and the uninstaller deletes itself with a batch file | Change the installer (04) |

## Files

1. [01-how-windows-decides.md](01-how-windows-decides.md): how SmartScreen, Defender, Smart App Control and Mark of the Web work
2. [02-code-signing.md](02-code-signing.md): picking a certificate, signing both EXEs, timestamping
3. [03-defender-false-positives.md](03-defender-false-positives.md): PyInstaller build changes, reporting false positives to Microsoft
4. [04-installer-behaviors.md](04-installer-behaviors.md): parts of `packaging/installer.py` that look like malware to scanners
5. [05-firewall-timeclock.md](05-firewall-timeclock.md): the firewall prompt for the phone time clock
6. [06-at-home-checklist.md](06-at-home-checklist.md): **start here at home**, step by step

## Order of work

1. **Test (no cost):** scan the current 1.8.1 Setup.exe and see exactly what flags it (06, part A).
2. **Build changes (no cost):** add a version-info resource, turn off UPX, build the PyInstaller bootloader from source (03).
3. **Installer changes (no cost):** stop using PowerShell for shortcuts, and replace the self-deleting batch file (04).
4. **Certificate (paid, needs identity checks, can take days):** start this early, because the checks take time (02).
5. **Sign builds:** add signing to `packaging/build.py` and the release skill (02).
6. **Report the signed build** to Microsoft if Defender still flags it (03).

Signing fixes the most: SmartScreen, Smart App Control, and most Defender heuristics treat signed files much better.
Without a certificate, steps 1 to 3 reduce Defender hits, but SmartScreen and Smart App Control will still block the file.
