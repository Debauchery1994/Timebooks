# 01: How Windows decides to warn

## Mark of the Web (MOTW)
- A file downloaded by a browser, email or chat app gets a hidden `Zone.Identifier` stream (ZoneId=3, Internet).
- SmartScreen and Smart App Control check only files that carry MOTW. A file copied from a USB stick usually doesn't
  have it, so it may **seem** fine on your PC and still be blocked on a customer's PC.
- Check: `Get-Content .\TimeBooks-Setup.exe -Stream Zone.Identifier`
- Remove, for testing only: `Unblock-File .\TimeBooks-Setup.exe`
- Add, to test like a download: `Set-Content .\TimeBooks-Setup.exe -Stream Zone.Identifier -Value "[ZoneTransfer]`nZoneId=3"`

## SmartScreen (Microsoft Defender SmartScreen)
- Reputation-based. It asks: has Microsoft seen this file hash or this signing certificate run safely on many PCs?
- **Unsigned:** every new build has a new hash, so every release starts at zero reputation and gets the blue box.
- **Signed:** reputation builds up on the **certificate**, so later releases inherit it. The first releases on a new
  certificate may still warn until enough people have run them.
- **EV certificates no longer skip the warning** (Microsoft changed this in 2024). EV vs OV is no longer worth the
  extra cost for SmartScreen.

## Smart App Control (SAC), Windows 11
- Turned on only on clean installs, and only if the PC qualifies. It can be switched to Evaluation, On or Off.
- When on, it **blocks** unsigned apps that the cloud doesn't already know. There's no "Run anyway" button.
- A valid signature from a trusted CA is the practical way through.
- Check: Windows Security > App & browser control > Smart App Control.

## Defender Antivirus
- Signature plus heuristic plus cloud ML. PyInstaller apps are a common false positive because malware uses the same
  bootloader. The `--onefile` layout (unpacks to `%TEMP%` and runs) looks especially suspicious.
- Behavior monitoring also watches what the program does: PowerShell launched by an unsigned EXE, self-deleting
  batch files, copying itself, writing Run/Uninstall registry keys.
- Detections often have generic names: `Trojan:Win32/Wacatac.*!ml`, `Trojan:Win32/Sabsik`, `Program:Win32/Contebrew`.
  `!ml` means a machine-learning guess, which is usually a false positive.

## What does NOT help
- Asking users to turn off Defender or SmartScreen.
- Zipping the EXE, or using a password-protected zip (it gets flagged differently, and looks worse).
- Renaming the file. Reputation follows the hash or certificate, not the name.
