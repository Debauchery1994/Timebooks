# 02: Code signing

## Why
Fixes SmartScreen over time, satisfies Smart App Control, lowers Defender heuristic scores, and shows
"Verified publisher: <your name>" instead of "Unknown publisher" in UAC and the Properties dialog.

## Certificate options (check prices and eligibility when buying; they change)
| Option | Roughly | Notes |
|---|---|---|
| **Microsoft Azure Artifact Signing** (formerly *Trusted Signing*) | ~US$10/month | Cloud signing, no USB token. Identity validation required; eligibility for individuals vs businesses and by country has changed over time, so check the current rules. Works with `signtool` through a dlib plugin. Certificates are short-lived, but timestamped signatures stay valid. **Probably the best fit if eligible.** |
| OV certificate from a CA (Sectigo, SSL.com, DigiCert, GlobalSign…), cloud HSM or USB token | ~US$200–500/year | Since 2023 the private key must live on hardware (token or the CA's cloud HSM). SSL.com eSigner and similar are cloud based, so no token is needed. |
| Certum "Open Source Code Signing" | cheap | Only for open-source projects; TimeBooks is a private repo, so probably **not** eligible. |
| EV certificate | more expensive | No longer gives instant SmartScreen reputation. Not worth it just for that. |
| Self-signed | free | **Useless** for other PCs: SmartScreen and SAC still block. Only for testing the signing step. |

### Decide before buying
- [ ] Sign as an **individual** (your legal name shows as publisher) or as the **business** (needs a business
      registration, D-U-N-S number or similar)?
- [ ] Publisher name you want users to see: `________________`
- [ ] Budget: monthly (Azure) or yearly (CA)?

Identity checks can take 1–10 business days, so start this first.

## What to sign
1. `dist\app\TimeBooks\TimeBooks.exe`: the app. **Must be signed before** `payload.zip` is built, or the installed
   copy is unsigned.
2. `dist\TimeBooks-Setup.exe`: the installer. It copies itself to `Uninstall.exe`, so that copy is signed too.
3. Optional: the `.pyd`/`.dll` files in the app folder. Python's and Tcl/Tk's own DLLs are mostly already signed;
   signing our unsigned ones doesn't hurt.

## Command (signtool, from the Windows SDK)
```powershell
signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /a /n "Publisher Name" TimeBooks.exe
signtool verify /pa /v TimeBooks.exe
```
- Always **timestamp** (`/tr` … `/td sha256`), so the signature stays valid after the certificate expires.
- Azure Artifact Signing instead uses `/dlib Azure.CodeSigning.Dlib.dll /dmdf metadata.json` in place of `/a /n`.

## Changes to `packaging/build.py` (outline)
```
main():
    pyinstaller(app ...)
    sign(DIST/app/TimeBooks/TimeBooks.exe)          # NEW, before zipping
    zip payload
    pyinstaller(setup ...)
    sign(DIST/TimeBooks-Setup.exe)                  # NEW
    verify both                                     # NEW, fail the build if unsigned

sign(path):
    - read signing settings from env vars or a local untracked file (never commit keys or secrets)
    - if not configured: print a loud "UNSIGNED BUILD" warning and carry on (for dev builds)
    - run signtool, check=True
```
- [ ] Add a step to the release skill (`.claude/skills/timebooks-release/SKILL.md`, section 3, "Build and check the
      installer"): `signtool verify /pa` must pass on both EXEs before pushing.
- [ ] Keep certificate credentials out of the repo (`.gitignore` any local signing config).

## After signing
- Right-click Setup.exe > Properties > Digital Signatures: shows your name, and the timestamp is present.
- The first few signed releases may still get SmartScreen warnings until the certificate builds reputation. Report
  the first signed build to Microsoft (see 03).
