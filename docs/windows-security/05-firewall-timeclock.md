# 05: Firewall prompt for the phone time clock

`timecard/timeclock.py` runs an HTTP server so phones on the shop Wi-Fi can clock in. When it listens on a network
address (`bind="0.0.0.0"` or the PC's LAN IP), Windows Defender Firewall shows "Windows Defender Firewall has
blocked some features of this app" **the first time**. This is expected, isn't a virus warning, and signing doesn't
remove it.

## What the user should click
- Tick **Private networks** only (the shop Wi-Fi should be set as Private). Leave Public unticked.
- Clicking Allow needs admin rights. If the user isn't admin, the rule isn't added and phones can't reach the page.

## Make it smoother
- [ ] In-app note next to the time-clock "Start" button: "Windows may ask to allow TimeBooks on the network. Choose
      Private networks."
- [ ] If phones can't connect, show a troubleshooting line: the network must be **Private**
      (Settings > Network & internet > Wi-Fi > the network > Network profile type = Private).
- [ ] Optional: the installer offers to add a firewall rule. **Downside:** that needs admin (UAC), and today the
      install is deliberately no-admin. Probably leave it to the prompt.
- The firewall rule is tied to the EXE path. Installs always go to the same folder, so it survives updates.
  Portable copies on a USB drive get a new prompt for each drive letter or path.

## Check
- `Get-NetFirewallRule -DisplayName "*TimeBooks*" | Get-NetFirewallApplicationFilter` shows the rule after allowing.
