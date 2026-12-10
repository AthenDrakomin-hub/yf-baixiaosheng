# YF 智能财经百晓生 · Windows 计划任务注册脚本（t7）
# ---------------------------------------------------------------------------
# 只生成/注册计划任务，**不自动联网**：任务体是调用 run_day.py，网络由该脚本运行时自行决定。
#
# 用法（管理员 PowerShell）：
#   .\schedule.ps1                      # 注册全部任务（默认 --offline 关闭，即联网跑）
#   .\schedule.ps1 -Offline             # 注册成离线自检模式（不联网，只用 fixture）
#   .\schedule.ps1 -Unregister          # 卸载本项目注册的所有任务
#   .\schedule.ps1 -DryRun              # 只打印将执行的注册命令，不实际注册
#
# 时间表（localhost 时区，按 PRD §4 四时段）：
#   07:30  盘前采集预热（只采集，不渲染）
#   08:30  盘前正式产出（--stage all 的 premarket 部分）
#   09:25—10:00 每 5 分钟  早盘量比涨停播报
#   11:35  午盘
#   15:10  收盘采集
#   18:00  晚间复盘（全量）
# ---------------------------------------------------------------------------

param(
    [switch]$Unregister,
    [switch]$Offline,
    [switch]$DryRun,
    [string]$TaskPrefix = "YF-Finance",
    [string]$Root = "D:\自动化任务\yf-finance-hub",
    [string]$Python = "C:\Users\88903\miniconda3\python.exe"
)

$ErrorActionPreference = "Stop"
$runDay = Join-Path $Root "scripts\run_day.py"
$archive = Join-Path $Root "scripts\archive.py"

if (-not (Test-Path $Python)) {
    Write-Error "Python 不存在：$Python（用 -Python 指定）"
    exit 2
}
if (-not (Test-Path $runDay)) {
    Write-Error "run_day.py 不存在：$runDay（用 -Root 指定项目根）"
    exit 2
}

# ---- 任务定义：名称 / 触发方式 / 传给 run_day 的参数 -------------------------
$tasks = @(
    @{ Name = "0730-collect";  Trigger = "Daily=07:30"; Args = @("--stage", "all", "--no-gates", "--no-archive") },
    @{ Name = "0830-pre";      Trigger = "Daily=08:30"; Args = @("--stage", "premarket") },
    @{ Name = "0925-scan";     Trigger = "Once=09:25";  Args = @("--stage", "scan") },
    @{ Name = "0930-scan";     Trigger = "Once=09:30";  Args = @("--stage", "scan") },
    @{ Name = "0935-scan";     Trigger = "Once=09:35";  Args = @("--stage", "scan") },
    @{ Name = "0940-scan";     Trigger = "Once=09:40";  Args = @("--stage", "scan") },
    @{ Name = "0945-scan";     Trigger = "Once=09:45";  Args = @("--stage", "scan") },
    @{ Name = "0950-scan";     Trigger = "Once=09:50";  Args = @("--stage", "scan") },
    @{ Name = "0955-scan";     Trigger = "Once=09:55";  Args = @("--stage", "scan") },
    @{ Name = "1000-scan";     Trigger = "Once=10:00";  Args = @("--stage", "scan") },
    @{ Name = "1135-midday";   Trigger = "Daily=11:35"; Args = @("--stage", "midday") },
    @{ Name = "1510-close";    Trigger = "Daily=15:10"; Args = @("--stage", "evening", "--no-gates") },
    @{ Name = "1800-evening";  Trigger = "Daily=18:00"; Args = @("--stage", "all") }
)

function Get-TaskName($n) { "$TaskPrefix-$n" }

function Show-Cmd($label, $command, $arguments) {
    Write-Host ("  " + $label)
    Write-Host ("    " + $command + " " + ($arguments -join " "))
}

# ---- 卸载 -------------------------------------------------------------------
if ($Unregister) {
    Write-Host "卸载 $TaskPrefix-* 计划任务："
    $found = Get-ScheduledTask -TaskName "$TaskPrefix-*" -ErrorAction SilentlyContinue
    if (-not $found) { Write-Host "  （没有已注册的任务）"; exit 0 }
    foreach ($t in $found) {
        if ($DryRun) { Show-Cmd "将删除" "Unregister-ScheduledTask" @("-TaskName", "`"$($t.TaskName)`"", "-Confirm:`$false") }
        else {
            Unregister-ScheduledTask -TaskName $t.TaskName -Confirm:$false
            Write-Host ("  已删除 " + $t.TaskName)
        }
    }
    exit 0
}

# ---- 注册 -------------------------------------------------------------------
$offlineArg = @()
if ($Offline) { $offlineArg = @("--offline") }

Write-Host "注册计划任务（前缀 $TaskPrefix，Offline=$Offline，DryRun=$DryRun）"
Write-Host "Python : $Python"
Write-Host "入口   : $runDay"
Write-Host ""

foreach ($t in $tasks) {
    $name = Get-TaskName $t.Name
    $argList = @($runDay) + $t.Args + $offlineArg
    $argString = ($argList | ForEach-Object { if ($_ -match "\s") { "`"$_`"" } else { $_ } }) -join " "

    $triggerSpec = $t.Trigger
    if ($triggerSpec -like "Daily=*") {
        $time = $triggerSpec.Split("=")[1]
        $triggerCmd = "New-ScheduledTaskTrigger -Daily -At $time"
    }
    else {
        $time = $triggerSpec.Split("=")[1]
        # Once 触发：注册当天单次；工作日循环由 0925—1000 的多个任务覆盖
        $triggerCmd = "New-ScheduledTaskTrigger -Once -At ((Get-Date).Date.AddHours($($time.Split(':')[0])).AddMinutes($($time.Split(':')[1])))"
    }

    $registerCmd = "Register-ScheduledTask -TaskName '$name' -Action (New-ScheduledTaskAction -Execute '$Python' -Argument '$argString' -WorkingDirectory '$Root') -Trigger ($triggerCmd) -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd -ExecutionTimeLimit (New-TimeSpan -Minutes 30)) -Force"

    if ($DryRun) {
        Show-Cmd "[$($t.Name)] $($t.Trigger)" "Register-ScheduledTask" @("-TaskName", "`"$name`"", "-Action", "(python $argString)")
        Write-Host "    原始命令：$registerCmd"
        continue
    }

    try {
        $action = New-ScheduledTaskAction -Execute $Python -Argument $argString -WorkingDirectory $Root
        if ($triggerSpec -like "Daily=*") {
            $trigger = New-ScheduledTaskTrigger -Daily -At $triggerSpec.Split("=")[1]
        }
        else {
            $hhmm = $triggerSpec.Split("=")[1].Split(":")
            $at = (Get-Date).Date.AddHours([int]$hhmm[0]).AddMinutes([int]$hhmm[1])
            $trigger = New-ScheduledTaskTrigger -Once -At $at
        }
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
        Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
            -Settings $settings -Description "YF 财经百晓生：$($t.Name)" -Force | Out-Null
        Write-Host ("  已注册 " + $name + "  [" + $t.Trigger + "]")
    }
    catch {
        Write-Warning ("注册失败 " + $name + "：" + $_.Exception.Message)
    }
}

Write-Host ""
Write-Host "完成。查看：Get-ScheduledTask -TaskName '$TaskPrefix-*' | Format-Table TaskName,State"
Write-Host "卸载：.\schedule.ps1 -Unregister"
Write-Host "提示：本脚本只负责注册，不触发任何网络请求；实际是否联网由 run_day.py 的 --offline 决定。"
