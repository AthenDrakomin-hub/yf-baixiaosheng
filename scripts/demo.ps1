<#
.SYNOPSIS
    YF 智能财经百晓生 · 一键演示
    依次执行：采集自检 → 跑一天（四份报告）→ 打印产物路径 → 起本地 Web 服务。

.DESCRIPTION
    默认离线（只用 data\fixtures，不联网，不会打源）。
    默认日期 2026-12-09（fixtures 基线日），避免覆盖已交付的 2026-12-10 产物。
    任何时候都不会修改 config\ 与 templates\。

.PARAMETER Online
    走联网采集（等价于去掉 --offline）。会真实请求外部接口，且会写入 output\<日期>\。

.PARAMETER Date
    指定交易日，格式 YYYY-MM-DD。离线默认 2026-12-09；联网时必须显式给。

.PARAMETER Port
    Web 服务端口，默认 8765。被占用时脚本报错并提示换端口。

.PARAMETER NoServer
    只跑采集与流水线，不起 Web 服务。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1
    离线全流程 + 起 Web（默认）。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -Online -Date 2026-12-10
    联网跑指定交易日（会覆盖 output\2026-12-10\，先备份）。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -NoServer -Port 8766
    只出报告不起服务。
#>
[CmdletBinding()]
param(
    [switch]$Online,
    [string]$Date = "",
    [int]$Port = 8765,
    [switch]$NoServer
)

$ErrorActionPreference = 'Stop'

# ---- 控制台与编码（中文不乱码） ----
try { chcp 65001 > $null } catch { }
$env:PYTHONIOENCODING = 'utf-8'
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }

# ---- 定位仓库根（脚本所在目录的上一级） ----
$root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $root 'scripts\run_day.py'))) {
    throw "未找到 scripts\run_day.py，请在仓库内运行本脚本（当前推断根目录：$root）"
}
Set-Location $root

# ---- 参数裁决 ----
$offline = -not $Online
if ($Date -eq "") {
    if ($Online) { throw "联网模式必须显式指定 -Date YYYY-MM-DD（默认日期是 fixtures 基线日，联网跑它会写出误导性产物）" }
    $Date = '2026-12-09'
}
$modeText = if ($offline) { '离线（fixtures）' } else { '联网（真实打源）' }

function Write-Step([string]$n, [string]$title) {
    Write-Host ""
    Write-Host ("=" * 78) -ForegroundColor DarkGray
    Write-Host ("[{0}] {1}" -f $n, $title) -ForegroundColor Cyan
    Write-Host ("=" * 78) -ForegroundColor DarkGray
}

function Write-Ok([string]$msg) { Write-Host ("  ✓ " + $msg) -ForegroundColor Green }
function Write-Warn2([string]$msg) { Write-Host ("  ! " + $msg) -ForegroundColor Yellow }

Write-Host ""
Write-Host "YF 智能财经百晓生 · 一键演示" -ForegroundColor White
Write-Host ("  仓库   : {0}" -f $root)
Write-Host ("  模式   : {0}" -f $modeText)
Write-Host ("  交易日 : {0}" -f $Date)
Write-Host ("  端口   : {0}" -f $Port)

# ---- 1. 采集自检 ----
Write-Step 1 '采集自检（collect_check.py）'
$ccArgs = @('scripts\collect_check.py')
if ($offline) { $ccArgs += '--offline' }
& python @ccArgs
if ($LASTEXITCODE -ne 0) { throw "采集自检失败（退出码 $LASTEXITCODE），后续步骤中止。排查见 README §8" }
Write-Ok "采集自检通过（退出码 0）"

# ---- 2. 跑一天 ----
Write-Step 2 ("跑一天（run_day.py {0}）" -f $Date)
$rdArgs = @('scripts\run_day.py', '--date', $Date)
if ($offline) { $rdArgs += '--offline' }
& python @rdArgs
if ($LASTEXITCODE -ne 0) { throw "run_day 失败（退出码 $LASTEXITCODE）。先看 output\$Date\run-log.json 的 gates 段" }
Write-Ok "run_day 通过（退出码 0，闸门已放行）"

# ---- 3. 产物清单 ----
Write-Step 3 '四份产物'
$outDir = Join-Path $root ("output\" + $Date)
$expected = @(
    @{ key = 'premarket'; label = '盘前（位01—05）' },
    @{ key = 'scan';      label = '早盘（位06—10）' },
    @{ key = 'midday';    label = '午盘（位11—15）' },
    @{ key = 'evening';   label = '晚间（位16—20）' }
)
$missing = 0
foreach ($e in $expected) {
    $md = Join-Path $outDir ($e.key + '.md')
    if (Test-Path $md) {
        $kb = [math]::Round((Get-Item $md).Length / 1KB, 1)
        Write-Host ("  · {0,-12} {1,7} KB  {2}" -f $e.key, $kb, $e.label) -ForegroundColor White
        Write-Host ("      {0}" -f $md) -ForegroundColor DarkGray
    }
    else {
        $missing++
        Write-Warn2 ("缺失：{0}" -f $md)
    }
}
$logPath = Join-Path $outDir 'run-log.json'
if (Test-Path $logPath) {
    Write-Host ("  · run-log.json  {0}" -f $logPath) -ForegroundColor DarkGray
}
if ($missing -gt 0) { Write-Warn2 ("有 {0} 份产物缺失，见上方路径" -f $missing) }
else { Write-Ok "四份产物齐全" }

# ---- 4. Web 服务 ----
Write-Step 4 'Web 控制台'
$url = "http://127.0.0.1:$Port/"
if ($NoServer) {
    Write-Warn2 "已按 -NoServer 跳过起服务"
    Write-Host ("  手动起：python -m http.server {0} --bind 127.0.0.1 -d web" -f $Port) -ForegroundColor Yellow
}
else {
    $busy = $null
    try { $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue } catch { }
    if ($busy) {
        Write-Warn2 ("端口 {0} 已被占用（PID {1}）。换端口：powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -Port 8766" -f $Port, ($busy | Select-Object -First 1).OwningProcess)
    }
    else {
        $srv = Start-Process -FilePath 'python' `
            -ArgumentList @('-m', 'http.server', "$Port", '--bind', '127.0.0.1', '-d', 'web') `
            -WorkingDirectory $root -WindowStyle Hidden -PassThru
        Start-Sleep -Seconds 2
        $code = $null
        try {
            $resp = Invoke-WebRequest -Uri ($url + 'index.html') -UseBasicParsing -TimeoutSec 10
            $code = $resp.StatusCode
        }
        catch { $code = 'ERR' }

        if ($code -eq 200) {
            Write-Ok ("Web 已启动（PID {0}），首页 200" -f $srv.Id)
        }
        else {
            Write-Warn2 ("服务已拉起（PID {0}）但首页探测返回 {1}，用户浏览器再试一次" -f $srv.Id, $code)
        }
        Write-Host ""
        Write-Host ("  打开：{0}" -f $url) -ForegroundColor Green
        Write-Host ("  停止：Stop-Process -Id {0}" -f $srv.Id) -ForegroundColor DarkGray
    }
}

# ---- 收尾 ----
Write-Host ""
Write-Host ("-" * 78) -ForegroundColor DarkGray
Write-Host "演示结束。产物目录：" -ForegroundColor White
Write-Host ("  {0}" -f $outDir) -ForegroundColor Green
if ($offline) {
    Write-Host ""
    Write-Host "  注意：本次为离线自检产物，报告 subtitle 已前置「离线自检数据，不可对外」。" -ForegroundColor Yellow
    Write-Host "        对外发布请用 -Online 重跑，并保留 data_gaps 披露。" -ForegroundColor Yellow
}
Write-Host ""
