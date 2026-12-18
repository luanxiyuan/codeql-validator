<#
Build the Windows app and an installer:   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
Result:
  dist\CodeQL Validator\CodeQL Validator.exe          (portable folder app)
  dist\CodeQL-Validator-<version>-setup.exe           (installer; needs Inno Setup 6, else only the portable zip)
  dist\CodeQL-Validator-<version>-portable.zip
Needs: Python 3.11.4+ (3.12+ recommended; python or py launcher) on PATH. Inno Setup 6 is optional: winget install JRSoftware.InnoSetup
The CodeQL CLI is NOT bundled (its license does not allow redistribution); the app uses an installed
CodeQL or downloads the official bundle from GitHub on first use (CodeQL dialog).
Runtime requirement on the target PC: Microsoft Edge WebView2 Runtime (preinstalled on Windows 10/11).
#>
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Name = "CodeQL Validator"
$Version = (Get-Content VERSION -Raw).Trim()

function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

# --- Python venv (separate from the macOS .venv) ---
$Venv = ".venv-win"
if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    if (Get-Command py -ErrorAction SilentlyContinue) { Invoke-Checked "py" @("-3", "-m", "venv", $Venv) }
    else { Invoke-Checked "python" @("-m", "venv", $Venv) }
}
$Py = "$Venv\Scripts\python.exe"
Invoke-Checked $Py @("-m", "pip", "install", "-q", "-r", "requirements.txt", "pyinstaller", "pillow")
New-Item -ItemType Directory -Force build, dist | Out-Null

# --- icon: draw the shield with Pillow ---
$IconArg = @()
@'
from PIL import Image, ImageDraw
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((48, 48, S - 48, S - 48), radius=210, fill=(47, 98, 217, 255))
k = 26
def P(x, y): return (512 + (x - 12) * k, 520 + (y - 12) * k)
shield = [P(12, 2), P(20, 5), P(20, 12), P(18.6, 16.4), P(12, 22), P(5.4, 16.4), P(4, 12), P(4, 5)]
d.line(shield + [shield[0]], fill="white", width=42, joint="curve")
d.line([P(9, 12), P(11, 14), P(15, 10)], fill="white", width=42, joint="curve")
img.save("build/icon.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
'@ | Set-Content -Encoding UTF8 build\make_icon.py
& $Py build\make_icon.py
if ((Test-Path build\icon.ico) -and ($LASTEXITCODE -eq 0)) { $IconArg = @("--icon", (Resolve-Path build\icon.ico).Path) }

# --- app (one-folder build starts faster than one-file and is what the installer packs) ---
Remove-Item -Recurse -Force "dist\$Name", build\pyi -ErrorAction SilentlyContinue
$PyiArgs = @("-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", $Name) + $IconArg + @(
    "--add-data", "$PWD\static;static",
    "--distpath", "dist", "--workpath", "build\pyi", "--specpath", "build", "$PWD\app.py")
Invoke-Checked $Py $PyiArgs
if (-not (Test-Path "dist\$Name\$Name.exe")) { throw "PyInstaller did not produce dist\$Name\$Name.exe" }

# --- portable zip ---
$Zip = "dist\CodeQL-Validator-$Version-portable.zip"
Remove-Item -Force $Zip -ErrorAction SilentlyContinue
Compress-Archive -Path "dist\$Name" -DestinationPath $Zip
Write-Host "Built $Zip"

# --- installer (Inno Setup) ---
$Iscc = @("$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc -and (Get-Command ISCC -ErrorAction SilentlyContinue)) { $Iscc = "ISCC" }
if (-not $Iscc) {
    Write-Warning "Inno Setup 6 not found: installer skipped (install with: winget install JRSoftware.InnoSetup). The portable zip is ready."
    exit 0
}
$IconLine = if ($IconArg.Count) { "SetupIconFile=$PWD\build\icon.ico" } else { "" }
@"
[Setup]
AppId={{6E1D7B64-4B0C-4C7E-9C2E-5D3A1F0C9A11}
AppName=$Name
AppVersion=$Version
AppPublisher=CodeQL Validator
DefaultDirName={autopf}\$Name
DefaultGroupName=$Name
UninstallDisplayIcon={app}\$Name.exe
OutputDir=$PWD\dist
OutputBaseFilename=CodeQL-Validator-$Version-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
$IconLine

[Files]
Source: "$PWD\dist\$Name\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\$Name"; Filename: "{app}\$Name.exe"
Name: "{autodesktop}\$Name"; Filename: "{app}\$Name.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\$Name.exe"; Description: "Launch $Name"; Flags: nowait postinstall skipifsilent
"@ | Set-Content -Encoding UTF8 build\installer.iss
Invoke-Checked $Iscc @("/Q", "build\installer.iss")
$Setup = "dist\CodeQL-Validator-$Version-setup.exe"
Write-Host ("Built $Setup ({0:N0} MB)" -f ((Get-Item $Setup).Length / 1MB))
