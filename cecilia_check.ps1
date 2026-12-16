# cecilia 服务端诊断（精简版）
# 用法：先让朋友【关掉所有服务端】，再双击 cecilia_check.bat（或右键用 PowerShell 运行本文件）。
# 1) 只读检查：exe/zon、端口占用、残留进程、最近启动日志。
# 2) 真实启动一次 cecilia.exe serve，抓真实输出。
# 3) 几秒后只结束【本脚本自己启动的那个进程】，绝不动别人的服务端。
# 输出：同目录 diag_report.txt，发回来即可。
param(
  [int]$HttpPort = 12401,
  [int]$GatePort = 20501
)

$ErrorActionPreference = "Continue"
$rep = New-Object System.Collections.Generic.List[string]
function S($t) { Write-Host $t; $script:rep.Add([string]$t) }
function Sec($t) { S ""; S ("=== " + $t + " ===") }
function ProcAlive($proc) {
  if ($null -eq $proc) { return $false }
  try { return (-not $proc.HasExited) } catch { return $false }
}
function Listening($port) {
  $c = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
  return ($c.Count -gt 0)
}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Root) { $Root = (Get-Location).Path }
$ServerDir = $Root
if (Test-Path (Join-Path $Root "cecilia\cecilia.exe")) { $ServerDir = Join-Path $Root "cecilia" }
$Exe = Join-Path $ServerDir "cecilia.exe"
$Zon = Join-Path $ServerDir "cecilia.zon"

S ("cecilia 服务端诊断   " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss"))

Sec "1. 文件"
S ("  目录: " + $ServerDir)
if (Test-Path $Exe) { S ("  cecilia.exe : " + (Get-Item $Exe).Length + " 字节") }
else { S "  [!] 没找到 cecilia.exe（脚本要放在 exe 那层，或它的上一层）" }
if (Test-Path $Zon) {
  $b = [System.IO.File]::ReadAllBytes($Zon)
  S ("  cecilia.zon : " + $b.Length + " 字节")
  if ($b.Length -ge 2 -and (($b[0] -eq 255 -and $b[1] -eq 254) -or ($b[0] -eq 254 -and $b[1] -eq 255))) {
    S "  [!] zon 是 UTF-16：cecilia 读不了，另存为 UTF-8 / ANSI"
  } elseif ($b.Length -ge 6 -and $b[0] -eq 239 -and $b[3] -eq 239) {
    S "  [!] zon 开头有两个 BOM：cecilia 读不了（单个 BOM 没事，两个就 invalid token）"
  }
} else { S "  没有 cecilia.zon（会用内置默认配置）" }

Sec "2. 端口现状"
$busy = $false
foreach ($port in @($HttpPort, $GatePort)) {
  $c = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
  if ($c.Count -eq 0) { S ("  " + $port + " : 空闲") }
  else {
    $busy = $true
    $procId = [int]$c[0].OwningProcess
    $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $procId) -ErrorAction SilentlyContinue
    S ("  " + $port + " : 被 pid " + $procId + " 占用  " + [string]$p.ExecutablePath)
  }
}
$procs = @(Get-CimInstance Win32_Process -Filter "Name='cecilia.exe'" -ErrorAction SilentlyContinue)
if ($procs.Count -gt 0) {
  S "  仍在运行的 cecilia.exe（本脚本不会动它们）："
  foreach ($p in $procs) { S ("    pid " + $p.ProcessId + "  " + [string]$p.ExecutablePath) }
}

Sec "3. 最近的启动日志"
$logs = @()
foreach ($d in @($Root, $ServerDir)) {
  $logs += @(Get-ChildItem -LiteralPath $d -Filter "cecilia_server_*.*" -File -ErrorAction SilentlyContinue)
}
$logs = @($logs | Sort-Object LastWriteTime -Descending | Select-Object -First 2)
if ($logs.Count -eq 0) { S "  没有 cecilia_server_*.err / .out" }
foreach ($f in $logs) {
  S ("  --- " + $f.Name + "  (" + $f.Length + " 字节) ---")
  if ($f.Length -eq 0) { S "      （0 字节 = 服务端一行日志都没写出来）" }
  foreach ($l in @(Get-Content -LiteralPath $f.FullName -Tail 20 -ErrorAction SilentlyContinue)) { S ("      " + $l) }
}

Sec "4. 真实启动一次（抓真实输出）"
if (-not (Test-Path $Exe)) {
  S "  没有 exe，无法测试。"
} elseif ($busy) {
  S "  [!] 端口仍被占用：说明还有服务端没关。请先全部关掉再运行本脚本。"
  S "      （占用者见第 2 节；本脚本不替你去杀别人的进程）"
} else {
  $tag = Get-Date -Format "yyyyMMdd_HHmmss"
  $out = Join-Path $env:TEMP ("cecilia_diag_" + $tag + ".out")
  $err = Join-Path $env:TEMP ("cecilia_diag_" + $tag + ".err")
  $argList = @("serve")
  if ($HttpPort -ne 12401) { $argList += ("--http-listen-address=127.0.0.1:" + $HttpPort) }
  if ($GatePort -ne 20501) { $argList += ("--gate-listen-address=127.0.0.1:" + $GatePort) }
  $p = $null
  try {
    $p = Start-Process -FilePath $Exe -ArgumentList $argList -WorkingDirectory $ServerDir -RedirectStandardOutput $out -RedirectStandardError $err -PassThru -WindowStyle Hidden
    S ("  已启动 pid " + $p.Id + "（命令：cecilia.exe " + ($argList -join " ") + "）")
  } catch {
    S ("  [!] 进程都创建不起来: " + $_.Exception.Message)
    S "      -> 基本是被杀软 / 权限拦了，把 cecilia.exe 加白名单再试"
  }

  if ($p -ne $null) {
    $ok = $false
    for ($i = 0; $i -lt 24; $i++) {
      Start-Sleep -Milliseconds 500
      if ((Listening $HttpPort) -and (Listening $GatePort)) { $ok = $true; break }
      if (-not (ProcAlive $p)) { break }
    }
    $errText = ""
    if (Test-Path $err) { $errText = [string](Get-Content $err -Raw) }

    if ($ok) {
      S "  结果：两个端口都正常监听"
      S "  -> 包和这台机器都没问题，是【启动器】那条链的事（隐藏窗口起不来/输出被吞），换启动方式即可。"
    } else {
      S "  结果：没能正常监听"
      if (-not [string]::IsNullOrWhiteSpace($errText)) {
        S "  服务端自己说的话（根因就在这里）："
        foreach ($l in ([regex]::Split($errText, "\r?\n"))) { if ($l.Trim() -ne "") { S ("    " + $l) } }
        if ($errText -match "invalid token") { S "  -> 配置 cecilia.zon 编码/内容坏了（见第 1 节提示）" }
        elseif ($errText -match "NotDir|storage root") { S "  -> 存档目录 cecilia-storage 被同名文件挡住或不可写，删掉/改名那个文件" }
        elseif ($errText -match "ACCESS_DENIED|failed to initialize") { S "  -> 端口被别的程序占着，先关掉它" }
      } else {
        S "  服务端一行输出都没有。"
        if (-not (ProcAlive $p)) { S "  -> exe 起来就退、且没留任何话：多半被杀软/权限拦了，加白名单再试" }
        else { S "  -> 进程活着但卡住不输出：多半被杀软挂起，或目录/权限问题，加白名单再试" }
        S ""
        S "  补充线索（针对一行输出都没有的情况）："
        try { S ("    系统: " + (Get-CimInstance Win32_OperatingSystem -ErrorAction Stop).Caption + "  " + [System.Environment]::OSVersion.VersionString + "  64位=" + [System.Environment]::Is64BitOperatingSystem) } catch { }
        try {
          $th = @(Get-MpThreatDetection -ErrorAction Stop | Where-Object { $_.Resources -match "cecilia" } | Select-Object -Last 3)
          if ($th.Count -eq 0) { S "    Defender：没有 cecilia 相关拦截记录" }
          foreach ($tt in $th) { S ("    Defender 拦截: " + $tt.InitialDetectionTime + "  " + ($tt.Resources -join ";")) }
        } catch { S "    Defender 拦截记录读不到（无权限或不是 Defender）" }
        try {
          $ev = @(Get-WinEvent -FilterHashtable @{LogName="Application"; ProviderName=@("Application Error","Windows Error Reporting"); StartTime=(Get-Date).AddHours(-6)} -ErrorAction Stop | Where-Object { $_.Message -match "cecilia" } | Select-Object -First 3)
          if ($ev.Count -eq 0) { S "    事件日志：近 6 小时没有 cecilia 崩溃记录" }
          foreach ($ee in $ev) { S ("    崩溃事件: " + $ee.TimeCreated + "  " + ([regex]::Split([string]$ee.Message, "?
")[0])) }
        } catch { S "    事件日志里没有 cecilia 崩溃记录（或读不到）" }
        S "    ★ 再让他开一个普通 cmd 窗口手动跑：cd /d 到 exe 目录，然后 cecilia.exe serve"
        S "      有任何弹窗（SmartScreen / 此应用无法运行 / 缺少 dll）都拍下来发回来"
      }
    }
    if (ProcAlive $p) {
      Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
      S ("  （已结束本脚本启动的 pid " + $p.Id + "；别人的进程没碰）")
    }
  }
}

$outFile = Join-Path $Root "diag_report.txt"
try { Set-Content -LiteralPath $outFile -Value $script:rep -Encoding UTF8 }
catch { $outFile = Join-Path $env:TEMP "diag_report.txt"; Set-Content -LiteralPath $outFile -Value $script:rep -Encoding UTF8 }
Write-Host ""
Write-Host ("报告已保存: " + $outFile + "   —— 把这个文件发回来就行")
