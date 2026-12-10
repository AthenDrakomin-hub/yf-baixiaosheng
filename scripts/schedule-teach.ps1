# 讲课文案包定时任务（独立于 run_day 的调度）
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\schedule-teach.ps1          # 注册
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\schedule-teach.ps1 -DryRun  # 只看命令
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\schedule-teach.ps1 -Unregister
#
# 四个时点（工作日）：
#   09:25  竞价选股   —— 抓 9:25 那一刻的量比排行，出 2-竞价选股.txt
#   11:40  午评(初版) —— 上午收盘数据
#   14:00  午评(定稿) —— 下午开盘后按老师发群时间重出
#   18:00  晚间复盘   —— 收盘数据
# 盘前策略不单独定时：08:30 跑一次 --mode premarket 即可（也可手动）。
param(
    [switch]$Unregister,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$TaskPrefix = "yf-teach"
$Root = Split-Path -Parent $PSScriptRoot
$Python = (Get-Command python).Source

$tasks = @(
    @{ Name = "0925-auction"; Trigger = "Daily=09:25"; Mode = "auction" },
    @{ Name = "1140-midday";  Trigger = "Daily=11:40"; Mode = "midday" },
    @{ Name = "1400-midday";  Trigger = "Daily=14:00"; Mode = "midday" },
    @{ Name = "1800-evening"; Trigger = "Daily=18:00"; Mode = "evening" }
)

function Show-Cmd([string]$cmd, [array]$arguments) {
    Write-Host ("    " + $cmd + " " + ($arguments -join " "))
}

if ($Unregister) {
    Write-Host "卸载 $TaskPrefix-* 计划任务："
    $found = Get-ScheduledTask -TaskName "$TaskPrefix-*" -ErrorAction SilentlyContinue
    if (-not $found) { Write-Host "  （没有已注册的任务）"; exit 0 }
    foreach ($t in $found) {
        if ($DryRun) { Show-Cmd "将删除:" @("Unregister-ScheduledTask", "-TaskName", $t.TaskName) }
        else {
            Unregister-ScheduledTask -TaskName $t.TaskName -Confirm:$false
            Write-Host ("  已删除: " + $t.TaskName)
        }
    }
    exit 0
}

Write-Host "注册讲课文案任务（前缀 $TaskPrefix，DryRun=$DryRun）"
Write-Host "Python: $Python"
Write-Host ""

foreach ($t in $tasks) {
    $name = "$TaskPrefix-" + $t.Name
    $script = Join-Path $Root "scripts\teach_pack.py"
    $argList = @("`"$script`"", "--mode", $t.Mode)
    $action = New-ScheduledTaskAction -Execute $Python -Argument ($argList -join " ") -WorkingDirectory $Root
    $time = ($t.Trigger -split "=")[1]
    $trigger = New-ScheduledTaskTrigger -Daily -At $time
    $days = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $time
    if ($DryRun) {
        Show-Cmd $Python $argList
        Write-Host ("    触发：工作日 " + $time)
        continue
    }
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $days -Description "YF 讲课文案：$($t.Mode) $time" -Force | Out-Null
    Write-Host ("  已注册: " + $name + "  工作日 " + $time)
}

Write-Host ""
Write-Host "提示：产出在 D:\自动化任务\yf-finance-hub\output\<日期>\teach\*.txt，直接打开复制即可。"
