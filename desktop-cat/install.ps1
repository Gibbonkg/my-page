# Савва: обновить, установить, создать ярлык на рабочем столе и запустить.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$here = $PSScriptRoot

Write-Host '1/5 Закрываю старого Савву...' -ForegroundColor Cyan
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'run_cat\.pyw|-m savva' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500

Write-Host '2/5 Скачиваю свежую версию...' -ForegroundColor Cyan
if (Get-Command git -ErrorAction SilentlyContinue) {
    git pull --ff-only
    if ($LASTEXITCODE -ne 0) { Write-Host 'git pull не получился, продолжаю с тем, что есть' -ForegroundColor Yellow }
}

Write-Host '3/5 Python и зависимости (первый раз — пара минут)...' -ForegroundColor Cyan
cmd /c "`"$here\setup.bat`""
if ($LASTEXITCODE -ne 0) { throw 'Установка не удалась — смотри сообщения выше.' }
$pythonw = Join-Path $here '.venv\Scripts\pythonw.exe'
$python = Join-Path $here '.venv\Scripts\python.exe'
$script = Join-Path $here 'run_cat.pyw'

Write-Host '4/5 Ярлык на рабочем столе...' -ForegroundColor Cyan
$icon = Join-Path $here 'savva.ico'
try { & $python (Join-Path $here 'tools\make_icon.py') $icon | Out-Null } catch { }
$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop 'Савва.lnk'
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnk)
$sc.TargetPath = $pythonw
$sc.Arguments = "`"$script`""
$sc.WorkingDirectory = $here
$sc.Description = 'Савва — котик на рабочем столе'
if (Test-Path -LiteralPath $icon) { $sc.IconLocation = "$icon,0" }
$sc.Save()
Write-Host "   Ярлык: $lnk"

Write-Host '5/5 Запускаю Савву!' -ForegroundColor Green
Start-Process -FilePath $pythonw -ArgumentList "`"$script`"" -WorkingDirectory $here
