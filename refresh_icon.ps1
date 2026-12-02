# 重建桌面「护眼提醒」快捷方式（图标从 %LOCALAPPDATA%\EyeGuard\eye.ico 取）
# 换过 make_icon.py 生成的图标后，双击本脚本即可让桌面图标跟着更新。
$ErrorActionPreference = 'Stop'

$proj = Split-Path -Parent $MyInvocation.MyCommand.Path
$srcIco = Join-Path $proj 'eye.ico'
$script = Join-Path $proj 'eye_guard.pyw'
$py = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $py) {
    $py = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\pythonw.exe'
}
if (-not (Test-Path $srcIco)) { throw "找不到图标：$srcIco" }
if (-not (Test-Path $script)) { throw "找不到主程序：$script" }
if (-not (Test-Path $py)) { throw "找不到 pythonw.exe：$py" }

# 图标放到普通用户目录，资源管理器才稳定认这个图标
$appDir = Join-Path $env:LOCALAPPDATA 'EyeGuard'
New-Item -ItemType Directory -Force -Path $appDir | Out-Null
$ico = Join-Path $appDir 'eye.ico'
Copy-Item $srcIco $ico -Force

$desk = [Environment]::GetFolderPath('Desktop')
$lnkPath = Join-Path $desk '护眼提醒.lnk'
Remove-Item $lnkPath -Force -ErrorAction SilentlyContinue

$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnkPath)
$s.TargetPath = $py
$s.Arguments = '"' + $script + '"'
$s.WorkingDirectory = $proj
$s.IconLocation = $ico + ',0'
$s.Description = '每 20 分钟提醒抬头望远眨眼'
$s.Save()

if (Test-Path "$env:SystemRoot\System32\ie4uinit.exe") {
    & "$env:SystemRoot\System32\ie4uinit.exe" -show 2>$null
}

Write-Host "已重建快捷方式：$lnkPath" -ForegroundColor Green
Write-Host "图标位置：$ico" -ForegroundColor DarkGray
Write-Host "目标：$py `"$script`"" -ForegroundColor DarkGray
