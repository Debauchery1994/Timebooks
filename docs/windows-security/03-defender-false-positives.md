# 03: Defender false positives (PyInstaller)

Current build (`packaging/build.py`): the app is `--onedir` (good), and **Setup.exe is `--onefile`** with the whole
app zipped inside it. The onefile installer is the most likely thing Defender flags.

## Free build changes, in order of value
1. **Version info resource.** *(done: `build.py` `version_file()`)* Unsigned EXEs with no company, product or version info look like throwaway malware.
   - Add a `version_info.txt` (PyInstaller `--version-file`) for both EXEs: CompanyName, FileDescription,
     ProductName "TimeBooks", ProductVersion from `timecard.__version__`, LegalCopyright, OriginalFilename.
   - Generate it in `build.py` from `__version__` so it never goes stale.
2. **No UPX.** *(done)* Pass `--noupx` (PyInstaller uses UPX automatically if it finds it on PATH). Packed binaries get flagged.
3. **Rebuild the PyInstaller bootloader from source.** The stock prebuilt bootloader is shared with lots of
   malware, so its bytes are on detection lists. A locally compiled one has different bytes.
   - Needs Visual Studio Build Tools (C++ workload).
   - `pip download pyinstaller==6.22.3 --no-binary :all:`, then in `bootloader\` run `python ./waf all`, then install
     that wheel into `.venv`.
   - Update `requirements-dev.txt` notes so the next build doesn't silently go back to the stock bootloader.
4. **Consider making Setup.exe not onefile.** Options:
   - (a) keep onefile but sign it (signing removes most of the suspicion), **or**
   - (b) ship a real installer built with Inno Setup (free, widely trusted, gives a proper uninstaller and fewer
     heuristics). It would replace `installer.py`'s install/uninstall parts but **not** its update flow and
     first-run workbook/PIN setup, which would need to move into the app's first run. A bigger change; only do it
     if signing plus 1–3 aren't enough.
5. **Keep the payload uncompressed or lightly compressed?** A high-entropy blob inside an EXE is a heuristic signal.
   Try `ZIP_STORED` and compare scan results (it makes the installer bigger).

## Reporting a false positive to Microsoft
- https://www.microsoft.com/en-us/wdsi/filesubmission > "Software developer" > Microsoft Defender Antivirus.
- Needs a Microsoft account. Upload the exact flagged file (or a zip of it), with the detection name and a short
  description: "Payroll/timecard desktop app built with PyInstaller; installer installs per-user to
  %LOCALAPPDATA%\Programs\TimeBooks."
- Usually answered in 1–3 days; when cleared, the definitions update.
- **Each new release is a new file.** Report again if the new build is flagged. Signing makes this needed far less often.

## Checking a build before release
- `MpCmdRun.exe -Scan -ScanType 3 -File "<path>\TimeBooks-Setup.exe"` (in `C:\Program Files\Windows Defender\`).
- Optionally upload to VirusTotal to see other vendors' results. **Note:** VirusTotal shares uploads with security
  vendors. The installer contains no customer data, but don't upload anything that does.
- [ ] Add "Defender scan of Setup.exe is clean" to the release skill checklist.
