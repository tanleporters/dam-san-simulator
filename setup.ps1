# Installs everything Dam-san simulator needs. Safe to run again: present components are skipped.
# Plain ASCII on purpose: Windows PowerShell 5.1 misreads UTF-8 without a BOM.
param([switch]$NoShortcut, [switch]$NoLogin)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads very slow on 5.1
Set-Location $PSScriptRoot
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$problems = @()

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Has($command) { [bool](Get-Command $command -ErrorAction SilentlyContinue) }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what that bai (ma $LASTEXITCODE)." } }
function Update-Path {
    $env:Path = @("$env:USERPROFILE\.local\bin",
        [Environment]::GetEnvironmentVariable('Path', 'Machine'),
        [Environment]::GetEnvironmentVariable('Path', 'User')) -join ';'
}

try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Can Windows 64-bit.' }
    Update-Path

    Step 'Visual C++ Runtime'
    $runtime = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if ($runtime.Installed -eq 1) { Write-Host 'Da co.' }
    else {
        $installer = Join-Path $env:TEMP 'vc_redist.x64.exe'
        Invoke-WebRequest 'https://aka.ms/vs/17/release/vc_redist.x64.exe' -OutFile $installer -UseBasicParsing
        $process = Start-Process $installer -ArgumentList '/install /passive /norestart' -Verb RunAs -Wait -PassThru
        if ($process.ExitCode -notin 0, 3010, 1638) { throw "Cai Visual C++ Runtime that bai (ma $($process.ExitCode))." }
    }

    Step 'uv (quan ly Python)'
    if (Has uv) { Write-Host 'Da co.' }
    else {
        Invoke-RestMethod 'https://astral.sh/uv/install.ps1' | Invoke-Expression
        Update-Path
        if (-not (Has uv)) { throw 'Khong cai duoc uv. Xem https://docs.astral.sh/uv/' }
    }

    Step 'Python va thu vien'
    uv sync --frozen
    Check 'uv sync (neu app dang mo, hay dong app roi chay lai)'

    Step 'Model Whisper (khoang 1.6 GB o lan dau)'
    $model = 'whisper-large-v3-turbo-int8-ov'
    # Always run: it verifies and resumes a download that was interrupted earlier.
    uv run --frozen hf download "OpenVINO/$model" --local-dir "models/$model"
    Check 'Tai model Whisper'

    Step 'Giong tieng Nhat (nghe mau)'
    $voiceCheck = 'from winrt.windows.media.speechsynthesis import SpeechSynthesizer as S; raise SystemExit(0 if any(v.language.startswith(''ja'') for v in S.all_voices) else 3)'
    uv run --frozen python -c $voiceCheck
    if ($LASTEXITCODE -eq 0) { Write-Host 'Da co.' }
    else {
        Write-Host 'Windows se hoi quyen quan tri. Buoc nay co the mat 10 phut tro len.'
        try {
            $command = 'try { Add-WindowsCapability -Online -Name Language.TextToSpeech~~~ja-JP~0.0.1.0 -ErrorAction Stop } catch { exit 1 }'
            $process = Start-Process powershell.exe -ArgumentList "-NoProfile -Command `"$command`"" -Verb RunAs -Wait -PassThru
            if ($process.ExitCode -ne 0) { throw "ma $($process.ExitCode)" }
        }
        catch {
            # The app works without it; only "listen to sample" needs the voice.
            $problems += 'Chua cai duoc giong tieng Nhat: Settings > Time & language > Speech > Add voices > Japanese.'
        }
    }

    Step 'Claude Code'
    if (Has claude) { Write-Host 'Da co.' }
    else {
        Invoke-RestMethod 'https://claude.ai/install.ps1' | Invoke-Expression
        Update-Path
        if (-not (Has claude)) { throw 'Khong cai duoc Claude Code. Xem https://code.claude.com/docs/en/setup' }
    }
    # Vietnamese dictation for the reply window (tinyasr); the app can also download it on first use.
    uv run python -m translator.voice
    if ($LASTEXITCODE) { $problems += 'Chua tai duoc model tinyasr (noi tieng Viet); app se tai lai khi dung lan dau.' }

    # The app needs options that old releases lack (they fail with "unknown option --safe-mode").
    if ((claude --help | Out-String) -notmatch '--safe-mode') {
        Write-Host 'Ban Claude Code cu, dang cap nhat...'
        claude update
        if ((claude --help | Out-String) -notmatch '--safe-mode') {
            $problems += 'Claude Code van la ban cu: chay "claude update" (cai bang winget thi "winget upgrade Anthropic.ClaudeCode").'
        }
    }
    # The installer does not always add its folder to PATH, and the app starts "claude" by name.
    $bin = "$env:USERPROFILE\.local\bin"
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ((Test-Path "$bin\claude.exe") -and ($userPath -split ';') -notcontains $bin) {
        [Environment]::SetEnvironmentVariable('Path', "$userPath;$bin".TrimStart(';'), 'User')
    }

    Step 'Dang nhap Claude'
    $loggedIn = $false
    try { $loggedIn = (claude auth status | Out-String | ConvertFrom-Json).loggedIn } catch { }
    if ($loggedIn) { Write-Host 'Da dang nhap.' }
    elseif ($NoLogin) { $problems += 'Chua dang nhap Claude: chay "claude auth login" hoac bam nut trong app.' }
    else {
        claude auth login
        if ($LASTEXITCODE -ne 0) { $problems += 'Dang nhap Claude chua xong: bam "Dang nhap Claude" trong app.' }
    }

    Step 'Ho so hop va shortcut'
    if (-not (Test-Path meeting.md)) { Copy-Item meeting.example.md meeting.md }
    if (-not $NoShortcut) {
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Dam-san simulator.lnk'))
        $shortcut.TargetPath = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
        $shortcut.Arguments = '-m translator'
        $shortcut.WorkingDirectory = $PSScriptRoot
        $shortcut.Save()
        Write-Host 'Da tao shortcut tren Desktop.'
    }

    Step 'Kiem tra: nap Whisper (lan dau co the mat vai phut)'
    $selfTest = 'from pathlib import Path; import numpy as np; from translator.asr import Whisper; w = Whisper(Path(''models/' + $model + '''), ''GPU'', []); w(np.zeros(16000, np.float32)); print(''Whisper chay tren'', w.device)'
    uv run --frozen python -c $selfTest
    Check 'Nap Whisper'

    Step 'Kiem tra: dich thu mot cau bang Claude'
    uv run --frozen python -m translator --check
    if ($LASTEXITCODE -ne 0) {
        $problems += 'Chua dich duoc: xem dong "DICH LOI" o tren. Thu "claude update" va "claude auth login".'
    }
}
catch {
    Write-Host "`nCAI DAT CHUA XONG: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Sua loi roi chay lai Setup.cmd.'
    exit 1
}

if ($problems) {
    Write-Host "`nXong, nhung con viec can lam:" -ForegroundColor Yellow
    $problems | ForEach-Object { Write-Host " - $_" }
}
else { Write-Host "`nCai dat xong. Mo 'Dam-san simulator' tren Desktop." -ForegroundColor Green }
