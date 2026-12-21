# Building the Windows installer

The Windows desktop package is an Electron installer that bundles the frozen
Python engine sidecar. Build it on 64-bit Windows; do not try to create the
Windows sidecar from macOS or Linux.

## Requirements

- Windows 10 or 11, x64.
- Python **3.11.9** (the retained 0.1.14 release build contract is exact).
- Node.js 22 or newer (the lockfile requires Node 22.12+).
- Git and an internet connection for the first dependency install.
- For a signed production installer: the Windows SDK SignTool, Microsoft
  Artifact Signing Client Tools, and the out-of-repository signing environment
  described below.

## Build an unsigned test installer

From the repository root in PowerShell:

```powershell
python -m venv .venv-win
$Python = (Resolve-Path .\.venv-win\Scripts\python.exe).Path

& $Python -m pip install --upgrade "pip==26.3"
& $Python -m pip install -e .
& $Python -m pip install -r desktop\windows-freeze-requirements.txt "pyinstaller==6.21.0"

.\desktop\build-win.ps1 -Python $Python -AllowUnsigned
```

The script verifies the retained release inputs, freezes the engine with
PyInstaller, runs the Windows Electron packaging step, and writes the NSIS
installer to:

`desktop\dist\LSE Terminal Beta Setup 0.1.14.exe`

The `-AllowUnsigned` switch is deliberately explicit. The resulting installer
is for local testing only; Windows may show SmartScreen warnings. Do not
distribute it as a production release.

## Build a signed production installer

Create the file
`%USERPROFILE%\.lse-signing\signing.env` outside the repository with the
Azure Artifact Signing service-principal and profile values required by
`desktop/sign-windows.js`:

- `AZURE_TENANT_ID`
- `AZURE_CLIENT_ID`
- `AZURE_CLIENT_SECRET`
- `LSE_SIGN_ENDPOINT`
- `LSE_SIGN_ACCOUNT`
- `LSE_SIGN_PROFILE`

Keep this file private and never commit it. Install the Windows 10/11 SDK
SignTool and Microsoft Artifact Signing Client Tools, then run the same
dependency setup above and invoke the build without `-AllowUnsigned`:

```powershell
.\desktop\build-win.ps1 -Python $Python
```

The default build is fail-closed: both the frozen engine executable and the
NSIS installer must have a valid, timestamped London Strategic Edge
Authenticode signature. A missing signing environment is not silently
accepted as a production build.

## Continuous integration

The `Windows installer` GitHub Actions workflow builds an unsigned test
installer on a Windows runner and uploads it as a workflow artifact. The
artifact is intended for installation/testing, not public production
distribution. Production signing remains tied to the external signing
environment and is not exposed as a repository secret or committed file.
