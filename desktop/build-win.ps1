# Public Windows build from the retained release source; no environment upgrades or old overlays.
# Provision the proved Python/dependencies first. Brue Connect is this repository's own brueconnect folder
# (the repository root is first on PYTHONPATH below, before anything the Python has installed).
param([string] $Python = "python", [string[]] $BuildDependencies = @(), [switch] $AllowUnsigned)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Desk = Join-Path $Root "desktop"
$env:PYTHONPATH = (Join-Path $Desk "vendor\lse_data_0_14") + [IO.Path]::PathSeparator + $Root + [IO.Path]::PathSeparator + $Desk
# Python 3.11 still ships distutils. PyInstaller inspects setuptools in an isolated
# child after distutils.core may already be imported; keep setuptools on stdlib
# distutils rather than letting _distutils_hack assert on the already-loaded module.
$env:SETUPTOOLS_USE_DISTUTILS = "stdlib"
& $Python -c "import distutils.core; import setuptools; print('Setuptools/distutils preflight:', setuptools.__version__)"
if ($LASTEXITCODE -ne 0) { throw "Setuptools/stdlib distutils preflight failed" }
if ($BuildDependencies) { $env:PYTHONPATH += [IO.Path]::PathSeparator + ($BuildDependencies -join [IO.Path]::PathSeparator) }
Set-Location $Root
& $Python (Join-Path $Desk "release_build_guard.py")
if ($LASTEXITCODE -ne 0) { throw "Release inputs differ from the proved build" }
$env:LSE_TERMINAL_CONFIG_DIR = Join-Path $Desk "pyi-work\isolated-config"
$env:BRUE_CONNECT_HOME = Join-Path $Desk "pyi-work\isolated-brue"
& $Python -m PyInstaller --noconfirm --clean --workpath (Join-Path $Desk "pyi-work") --distpath (Join-Path $Desk "pyi-dist") (Join-Path $Desk "lset-server-windows.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
# Replace only generated sidecar output, never an installed application.
$Target = Join-Path $Desk "sidecar\lset-server"
if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
New-Item -ItemType Directory -Force (Join-Path $Desk "sidecar") | Out-Null
Copy-Item -Recurse (Join-Path $Desk "pyi-dist\lset-server") $Target
$Engine = Join-Path $Target "lset-server.exe"
$Hook = Join-Path $Desk "sign-windows.js"
& node -e "require(process.argv[1])({path:process.argv[2],hash:'sha256'}).catch(e=>{console.error(e.message);process.exit(1)})" $Hook $Engine
if ($LASTEXITCODE -ne 0) { throw "Windows engine signing failed" }
function Confirm-Signature([string] $File) {
    $sig = Get-AuthenticodeSignature -LiteralPath $File
    if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Subject -notmatch 'CN=London Strategic Edge(,|$)') {
        throw "Missing a valid timestamped London Strategic Edge signature on $File"
    }
}
if ($AllowUnsigned) { Write-Warning "Building an unsigned test installer (-AllowUnsigned)." } else { Confirm-Signature $Engine }
Set-Location $Desk
npm.cmd ci --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw "Locked Electron dependencies failed" }
npx.cmd --no-install electron-builder --win --publish never
if ($LASTEXITCODE -ne 0) { throw "Public Windows packaging failed" }
$Package = Get-Content -LiteralPath (Join-Path $Desk "package.json") -Raw | ConvertFrom-Json
if (-not $AllowUnsigned) {
    Confirm-Signature (Join-Path $Desk "dist/win-unpacked/LSE Terminal.exe")
    Confirm-Signature (Join-Path $Desk ("dist/LSE Terminal Beta Setup " + $Package.version + ".exe"))
    Write-Output "Built and signed LSE Terminal for Windows."
} else {
    Write-Warning "Installer is unsigned. Windows SmartScreen may warn; do not distribute this as a production release."
    Write-Output "Built unsigned LSE Terminal test installer for Windows."
}
