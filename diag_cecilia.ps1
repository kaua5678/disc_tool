# 盘子工坊 · cecilia 服务端诊断（只读脚本）
#
# ===================== 三条硬规矩（改这个脚本前先读）=====================
#  1) 绝不监听 / 绑定 12401、20501 —— 那是「正在跑的服务端」的地盘。
#     脚本一 bind，他那边在线的人被踢；两个服务端同端口也会互相打架。
#  2) 绝不动正在跑的服务端进程，只读它的信息（pid / 路径 / 端口归属）。
#  3) 需要「真跑一次」时，只跑【临时目录里的副本】：换名字、换端口、换 storage，
#     跑完立刻杀掉。他的 cecilia-storage / 存档一个字节都不碰。
# =====================================================================
#
# 用法（放在包里、或放在游戏根目录，都行）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\diag_cecilia.ps1
# 可选参数：
#   -NoSelfTest        只做只读检查，不跑「副本自检」
#   -OutFile 路径       报告写到哪（默认脚本同目录「diag_report.txt」）
#   -PortBase 端口      自检用的起始空闲端口（默认 32401，永远跳过 12401/20501）

param(
  [string]$OutFile = "",
  [switch]$NoSelfTest,
  [int]$PortBase = 32401
)

$ErrorActionPreference = "Continue"

# 控制台中文（.bat 里已经 chcp 65001；直接跑 .ps1 时这里兜底）
try {
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [Console]::OutputEncoding = $utf8
  $OutputEncoding = $utf8
} catch { }

$script:Report = New-Object System.Collections.Generic.List[string]

function Say([string]$t) {
  Write-Host $t
  $script:Report.Add($t)
}

function Head([string]$t) {
  Say ""
  Say ("=== " + $t + " ===")
}

function GetListenOwner([int]$port) {
  # 只读：问系统「谁在听这个端口」。脚本自己永远不 bind，也不去连它。
  $conns = @()
  try {
    $conns = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop)
  } catch {
    # 老系统没有 NetTCPConnection（Win7 的 PS 3.x），退回 netstat 解析
    $lines = @()
    try { $lines = @(netstat -ano -p TCP) } catch { }
    foreach ($ln in $lines) {
      $f = ([string]$ln).Trim() -split "\s+"
      if ($f.Count -ge 5 -and $f[3] -ieq "LISTENING") {
        $localPort = 0
        try { $localPort = [int]($f[1].Split(":")[-1]) } catch { continue }
        if ($localPort -eq $port) { return [int]$f[4] }
      }
    }
    return 0
  }
  if ($conns.Count -eq 0) { return 0 }
  return [int]$conns[0].OwningProcess
}

function TestPortListening([int]$port) {
  return ((GetListenOwner $port) -ne 0)
}

function DescribePid([int]$procId) {
  $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $procId) -ErrorAction SilentlyContinue
  if (-not $p) { return ("pid " + $procId + "（进程已退出）") }
  return ([string]$p.Name + " pid " + $procId + " -> " + [string]$p.ExecutablePath)
}

# ---------------------------------------------------------------- 0. 找目录
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Root) { $Root = (Get-Location).Path }

$cands = New-Object System.Collections.Generic.List[string]
$cands.Add((Join-Path $Root "cecilia"))
$cands.Add($Root)
$parentDir = Split-Path -Parent $Root
if ($parentDir) {
  $cands.Add((Join-Path $parentDir "cecilia"))
  $cands.Add($parentDir)
}

$ServerDir = ""
$found = New-Object System.Collections.Generic.List[string]
foreach ($c in $cands) {
  if (-not $c) { continue }
  if ((Test-Path (Join-Path $c "cecilia.exe")) -or (Test-Path (Join-Path $c "cecilia.zon"))) {
    if (-not $found.Contains($c)) { $found.Add($c) }
    if ($ServerDir -eq "") { $ServerDir = $c }
  }
}
if ($ServerDir -eq "") { $ServerDir = $Root }

$Exe = Join-Path $ServerDir "cecilia.exe"
$Zon = Join-Path $ServerDir "cecilia.zon"
$Storage = Join-Path $ServerDir "cecilia-storage"

Say ("盘子工坊 · 服务端诊断（只读）   " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss"))
Say "本脚本不占用 12401 / 20501，也不动正在跑的服务端。"

# ------------------------------------------------------------ 1. 基本信息
Head "1. 目录与文件"
Say ("  脚本所在目录 : " + $Root)
Say ("  服务端目录   : " + $ServerDir)
if ($found.Count -gt 1) {
  Say "  [!] 找到多处 cecilia.exe / cecilia.zon："
  foreach ($f in $found) { Say ("      " + $f) }
  Say "      -> 本脚本用第一处；多份并存很容易「启动的不是你以为的那份」"
}
if ($ServerDir -eq $Root) {
  Say "  布局：★ 平铺（cecilia.exe 就在这一层）—— 包里原本是 cecilia 子目录，平铺也能跑"
}
# 服务端是按【工作目录】找 cecilia.zon 的：exe 和 zon 分家就会「改了不生效、还不报错」
if ($ServerDir -ne $Root) {
  $rootZon = Join-Path $Root "cecilia.zon"
  if (Test-Path $rootZon) {
    Say "  [!] 两份 cecilia.zon（" + $ServerDir + " 和 " + $Root + "）"
    Say "      服务端读的是【启动时的工作目录】那一份；启动器 cd 到哪就读哪份 —— 很容易「改了不生效」"
    Say "      修法：只留一份（通常留 exe 同目录那份），另一份改名备份"
  }
}
if (Test-Path $Exe) {
  Say ("  cecilia.exe  : True   " + (Get-Item $Exe).Length + " 字节")
  try { Say ("  exe sha256   : " + (Get-FileHash -LiteralPath $Exe -Algorithm SHA256).Hash.Substring(0,16) + "…") } catch { }
} else {
  Say "  cecilia.exe  : ★ 没有 —— 服务端没法启动"
}
if (Test-Path $Zon) {
  Say ("  cecilia.zon  : True   " + (Get-Item $Zon).Length + " 字节")
} else {
  Say "  cecilia.zon  : ★ 没有 —— 服务端会用编译期默认值，你自己的版本/危局配置全丢"
}
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Say ("  管理员权限   : " + $isAdmin + "   用户: " + $env:USERNAME)

Head "2. 盘符类型（网络映射盘 / 可移动盘跑服务端容易出问题）"
Get-CimInstance Win32_LogicalDisk -ErrorAction SilentlyContinue | ForEach-Object {
  $kind = "本地磁盘"
  if ($_.DriveType -eq 4) { $kind = "★ 网络映射盘" }
  if ($_.DriveType -eq 2) { $kind = "可移动磁盘" }
  Say ("  " + $_.DeviceID + "  " + $kind + "  " + [string]$_.VolumeName)
}
if ($ServerDir.Length -ge 2) {
  $driveLetter = $ServerDir.Substring(0,1)
  Say ("  服务端在 " + $driveLetter + ": 盘上")
  $devId = $driveLetter + ':'
  $ourDisk = Get-CimInstance Win32_LogicalDisk -ErrorAction SilentlyContinue | Where-Object { $_.DeviceID -eq $devId }
  if ($ourDisk -and $ourDisk.DriveType -eq 4) {
    Say "  [!] ★ 这是网络映射盘（不是本地硬盘）"
    Say "      映射盘只对「你自己的那个登录会话」可见 —— 隐藏子进程、管理员权限进程、"
    Say "      服务进程经常看不到它。表现就是「脚本说起来了，但服务端根本没跑、端口永远不监听」。"
    Say "      修法：把整个包挪到本地硬盘（C: / D: / E: 都行）再启动。"
  }
}

# --------------------------------------------------------- 3. 端口归属（只读）
Head "3. 端口 12401 / 20501 现在是谁的（只看，不占）"
foreach ($port in @(12401, 20501)) {
  $ownerPid = GetListenOwner $port
  if ($ownerPid -eq 0) {
    Say ("  " + $port + " : 空闲（没有程序在听）")
  } else {
    Say ("  " + $port + " : 在用 -> " + (DescribePid $ownerPid))
    $op = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $ownerPid) -ErrorAction SilentlyContinue
    if ($op -and $op.ExecutablePath) {
      if ((Test-Path $Exe) -and ([string]$op.ExecutablePath -ieq $Exe)) {
        Say "        -> 就是你包里这个 cecilia.exe（你自己的服务端在跑，正常）"
      } else {
        Say "        -> [!] 不是你包里这个（别人的包 / 别的服务端在跑）"
        Say "           两个服务端不能同时跑：要么用那台（用它自己的启动器），要么先停它再开你这台"
      }
    }
  }
}

Head "4. 正在跑的 cecilia 进程（只读，不会去杀）"
$procs = @(Get-CimInstance Win32_Process -Filter "Name='cecilia.exe'" -ErrorAction SilentlyContinue)
if ($procs.Count -eq 0) {
  Say "  没有 cecilia.exe 在跑"
} else {
  foreach ($p in $procs) {
    Say ("  pid " + $p.ProcessId + "  启动于 " + [string]$p.CreationDate)
    Say ("     exe : " + [string]$p.ExecutablePath)
    Say ("     cmd : " + [string]$p.CommandLine)
  }
}

# ------------------------------------------------------------- 5. 启动日志
Head "5. 启动日志（cecilia_server_*.err / *.out）—— 真正的原因通常只写在这里"
$logs = @()
$logDirs = @($Root, $ServerDir)
$up1 = Split-Path -Parent $Root
if ($up1) { $logDirs += $up1 }
if ($parentDir) { $logDirs += $parentDir }
foreach ($d in $logDirs) {
  if (-not $d) { continue }
  $logs += @(Get-ChildItem -LiteralPath $d -Filter "cecilia_server_*.*" -File -ErrorAction SilentlyContinue)
}
$logs = @($logs | Sort-Object LastWriteTime -Descending)
if ($logs.Count -eq 0) {
  Say "  没找到 cecilia_server_*.err / *.out"
  Say "  -> 服务端可能压根没起来（或者日志被删了）"
} else {
  $n = 0
  foreach ($lg in $logs) {
    $n = $n + 1
    if ($n -gt 3) { break }
    Say ("  --- " + $lg.FullName + "  (" + $lg.Length + " 字节, " + $lg.LastWriteTime + ") ---")
    $tail = @(Get-Content -LiteralPath $lg.FullName -Tail 30 -ErrorAction SilentlyContinue)
    if ($tail.Count -eq 0) { Say "      （空文件）" }
    foreach ($line in $tail) { Say ("      " + $line) }
  }
}

# ------------------------------------------- 5.5 启动器链（只读，不执行任何脚本）
Head "5.5 这台机器上谁在当启动器（只找文件，绝不执行）"
Say "  ★ 本脚本不运行、不修改任何启动器脚本，只把文件列出来。"
# 只扫「当前层 / 服务端层」，加上「看起来像游戏根」的上一层，
# 不然会把 %TEMP% 里成百上千个无关脚本全列出来。
$scanDirs = @($Root, $ServerDir)
$gameMarkers = @("ZenlessZoneZeroBeta.exe", "ZenlessZoneZeroBeta_Data", "cecilia-bootstrap.exe", "harp.dll")
foreach ($cand in @($parentDir, $up1)) {
  if (-not $cand) { continue }
  foreach ($gm in $gameMarkers) {
    if (Test-Path (Join-Path $cand $gm)) { if (-not $scanDirs.Contains($cand)) { $scanDirs += $cand }; break }
  }
}
$seenLauncher = @{}
foreach ($d in $scanDirs) {
  if (-not $d) { continue }
  $cands2 = @()
  $cands2 += @(Get-ChildItem -LiteralPath $d -Filter "*.ps1" -File -ErrorAction SilentlyContinue)
  $cands2 += @(Get-ChildItem -LiteralPath $d -Filter "*.bat" -File -ErrorAction SilentlyContinue)
  $cands2 += @(Get-ChildItem -LiteralPath $d -Filter "*.cmd" -File -ErrorAction SilentlyContinue)
  $cands2 += @(Get-ChildItem -LiteralPath $d -Filter "*.exe" -File -ErrorAction SilentlyContinue)
  foreach ($f in $cands2) {
    if ($seenLauncher.ContainsKey($f.FullName)) { continue }
    $isLauncher = $false
    if ($f.Extension -ieq ".ps1" -or $f.Extension -ieq ".bat" -or $f.Extension -ieq ".cmd") {
      try {
        $txt = Get-Content -LiteralPath $f.FullName -Raw -ErrorAction Stop
        if ($txt -match "cecilia\.exe") { $isLauncher = $true }
      } catch { }
    } else {
      # exe：只有名字里带 cecilia 的才算候选（避免把游戏本体列进来）
      if ($f.Name -like "*cecilia*") { $isLauncher = $true }
    }
    if ($f.FullName -ieq $MyInvocation.MyCommand.Path) { continue }
    if ($isLauncher) {
      $seenLauncher[$f.FullName] = $true
      if ($seenLauncher.Count -le 12) { Say ("  " + $f.FullName + "   (" + $f.Length + " 字节)") }
    }
  }
}
if ($seenLauncher.Count -eq 0) {
  Say "  没找到提到 cecilia.exe 的启动器 —— 那你要么手动开服务端，要么启动器在别处"
} else {
  if ($seenLauncher.Count -gt 12) { Say ("  …（还有 " + ($seenLauncher.Count - 12) + " 个，已省略）") }
  Say "  ★ 用哪个启动器决定日志写在哪；别人给的启动器我们不改、也不运行。"
}

# ------------------------------------------------------------ 6. 配置健康度
Head "6. cecilia.zon 能不能被服务端读（编码是最常见的坑）"
if (-not (Test-Path $Zon)) {
  Say "  [!] 没有 cecilia.zon"
} else {
  $bytes = [System.IO.File]::ReadAllBytes($Zon)
  Say ("  大小 : " + $bytes.Length + " 字节")
  if ($bytes.Length -eq 0) { Say "  [!] 空文件 —— 服务端读不了" }
  # 实测（2026-12-07，包里这个 3.5.1 的 exe）：
  #   单个 UTF-8 BOM  → 能正常解析（cecilia 会跳过它）
  #   两个 BOM       → error: cecilia.zon:1:4: expected expression, found invalid token
  #   UTF-16(含BOM)  → error: cecilia.zon:1:1: ... found invalid token（每条注释都变乱码）
  $hasBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 239 -and $bytes[1] -eq 187 -and $bytes[2] -eq 191)
  $doubleBom = ($bytes.Length -ge 6 -and $bytes[3] -eq 239 -and $bytes[4] -eq 187 -and $bytes[5] -eq 191)
  $utf16 = ($bytes.Length -ge 2 -and (($bytes[0] -eq 255 -and $bytes[1] -eq 254) -or ($bytes[0] -eq 254 -and $bytes[1] -eq 255)))
  if ($utf16) {
    Say "  [!] ★ 这是 UTF-16 编码 —— cecilia 读不了（会报 invalid token 然后卡在「按任意键」）"
    Say "      修法：记事本「另存为」选 UTF-8（带不带 BOM 都行）或 ANSI"
  } elseif ($doubleBom) {
    Say "  [!] ★ 文件开头有两个 UTF-8 BOM —— cecilia 读不了（error: cecilia.zon:1:4: invalid token）"
    Say "      多半是「用 PowerShell 的 Set-Content -Encoding UTF8 又写了一遍已经带 BOM 的文件」"
    Say "      修法：把开头那 3 个字节删掉（或另存为 UTF-8 一次即可）"
  } elseif ($hasBom) {
    Say "  UTF-8 BOM : 有（实测这个 exe 能正常跳过，不是问题）"
  } else {
    Say "  UTF-8 BOM : 没有（正常）"
  }
  $hasNonAscii = $false
  foreach ($b in $bytes) { if ($b -gt 127) { $hasNonAscii = $true; break } }
  Say ("  含非 ASCII 字节 : " + $hasNonAscii + "（注释里打中文没问题，只要编码对）")
}

# ------------------------------------------------------------- 7. 存档目录
Head "7. 存档目录 cecilia-storage"
if (-not (Test-Path $Storage)) {
  Say ("  " + $Storage + "  还没有 —— 首次成功启动后才会生成")
} elseif (-not (Test-Path $Storage -PathType Container)) {
  Say ("  [!] " + $Storage + " 是个「文件」不是文件夹 —— 服务端会 NotDir 报错后卡住")
  Say "      修法：把它改名/删掉，让服务端自己建目录"
} else {
  Say ("  " + $Storage + "  存在")
  $players = Join-Path $Storage "players"
  if (Test-Path $players) {
    $bins = @(Get-ChildItem -LiteralPath $players -Filter *.bin -File -ErrorAction SilentlyContinue)
    if ($bins.Count -eq 0) { Say "    players 里没有存档（还没登录过）" }
    foreach ($bf in $bins) {
      $head4 = ""
      try {
        $fs = [System.IO.File]::OpenRead($bf.FullName)
        $buf = New-Object byte[] 4
        $null = $fs.Read($buf, 0, 4)
        $fs.Close()
        $head4 = "  头 4 字节 = " + ($buf -join ",")
      } catch { }
      Say ("    " + $bf.Name + "  " + $bf.Length + " 字节" + $head4)
    }
  }
}

# ------------------------------------------------------------- 8. 客户端补丁
Head "8. 客户端补丁（cecilia-bootstrap.exe / harp.dll 必须在游戏根）"
$clientRoot = $parentDir
if (-not $clientRoot) { $clientRoot = $Root }
$candDirs = @($clientRoot, $Root)
foreach ($nm in @("cecilia-bootstrap.exe", "harp.dll")) {
  $hit = @()
  foreach ($d in $candDirs) {
    $full = Join-Path $d $nm
    if (Test-Path $full) { $hit += $full }
  }
  $stPath = Join-Path (Join-Path $Root "storyteller") $nm
  if (Test-Path $stPath) { $hit += $stPath }
  if ($hit.Count -eq 0) {
    Say ("  [!] 找不到 " + $nm)
  } else {
    foreach ($h in $hit) { Say ("  有 : " + $h) }
  }
}
$stHarp = Join-Path (Join-Path $Root "storyteller") "harp.dll"
$rootHarp = Join-Path $Root "harp.dll"
if (-not (Test-Path $rootHarp) -and (Test-Path $stHarp)) {
  Say "  [!] 补丁还在 storyteller 子目录里 —— 必须复制到游戏根目录（和 ZenlessZoneZeroBeta.exe 同一层）才生效"
}

# ------------------------------------- 8.5 隐藏子进程能不能「看见」这个目录
Head "8.5 隐藏子进程能不能看见服务端目录（映射盘 / 权限 的唯一证据）"
Say "  启动器是用 WMI 起一个隐藏 cmd.exe 再去跑 cecilia.exe 的。"
Say "  如果那个隐藏进程看不到这个目录（映射盘、管理员会话、权限不对），"
Say "  表现就是「脚本打印 cecilia started, pid XXX，但端口永远不监听」。"
Say "  下面只让它写一个标记文件到 %TEMP%，不碰端口、不碰服务端。"
$marker = Join-Path $env:TEMP ("diag_see_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".txt")
$markerCmd = Join-Path $env:TEMP ("diag_see_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".bat")
$Q = [char]34
$batLines = @()
$batLines += "@echo off"
$batLines += ("cd /d " + $Q + $ServerDir + $Q + " 1>nul 2>&1")
$batLines += ("if errorlevel 1 (echo CD=FAIL>>" + $Q + $marker + $Q + ") else (echo CD=OK>>" + $Q + $marker + $Q + ")")
$batLines += ("if exist " + $Q + $Exe + $Q + " (echo EXE=YES>>" + $Q + $marker + $Q + ") else (echo EXE=NO>>" + $Q + $marker + $Q + ")")
$batLines += ("if exist " + $Q + $Zon + $Q + " (echo ZON=YES>>" + $Q + $marker + $Q + ") else (echo ZON=NO>>" + $Q + $marker + $Q + ")")
$batLines += ("cd >>" + $Q + $marker + $Q + " 2>&1")
try {
  Set-Content -LiteralPath $markerCmd -Value $batLines -Encoding ASCII
  $mc = [System.Management.ManagementClass]::new("Win32_ProcessStartup")
  $si = $mc.CreateInstance()
  $si["ShowWindow"] = 0
  $pc = [System.Management.ManagementClass]::new("Win32_Process")
  $in = $pc.GetMethodParameters("Create")
  $in["CommandLine"] = "cmd.exe /c " + $Q + $markerCmd + $Q
  $in["CurrentDirectory"] = $env:TEMP
  $in["ProcessStartupInformation"] = $si
  $res = $pc.InvokeMethod("Create", $in, $null)
  Start-Sleep -Seconds 2
  if (Test-Path $marker) {
    $mtext = @(Get-Content -LiteralPath $marker -ErrorAction SilentlyContinue)
    $cdLine = @($mtext | Where-Object { $_ -like "CD=*" })
    $exeLine = @($mtext | Where-Object { $_ -like "EXE=*" })
    $zonLine = @($mtext | Where-Object { $_ -like "ZON=*" })
    $whereLine = @($mtext | Where-Object { $_ -notlike "CD=*" -and $_ -notlike "EXE=*" -and $_ -notlike "ZON=*" })
    Say ("  隐藏子进程 : cd 进去=" + ([string]($cdLine -join ",")) + "  " + ([string]($exeLine -join ",")) + "  " + ([string]($zonLine -join ",")))
    if ($whereLine.Count -gt 0) { Say ("  它看到的当前目录 : " + ([string]$whereLine[0]).Trim()) }
    if (($cdLine -join ",") -like "*FAIL*") {
      Say "  [!] ★ 隐藏子进程 cd 不进这个目录 —— 大概率是「映射盘对服务会话不可见」，或者权限不对"
      Say "      这就是「脚本说起来了，但服务端根本没跑」的根因：把整个包挪到本地硬盘再试"
    }
  } else {
    Say "  [!] 连标记文件都没写出来 —— 隐藏子进程被拦了（杀软 / 组策略），或者 WMI 起进程被禁"
  }
} catch {
  Say ("  [!] 这一步没做成：" + $_.Exception.Message)
}
Remove-Item -LiteralPath $markerCmd -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue

# --------------------------------------------------------- 9. 隔离自检
Head "9. 隔离自检：把 exe 复制到临时目录，换端口、换存档目录，真跑一次"
Say "  （不碰 12401 / 20501，不碰你的存档；跑完立刻关掉）"
if ($NoSelfTest) {
  Say "  已用 -NoSelfTest 跳过"
} elseif (-not (Test-Path $Exe)) {
  Say "  [!] 找不到 cecilia.exe，跳过"
} else {
  $tmp = Join-Path $env:TEMP ("disc_diag_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
  New-Item -ItemType Directory -Path $tmp -Force | Out-Null
  $tmpExe = Join-Path $tmp "cc_selftest.exe"
  $copied = $false
  try {
    Copy-Item -LiteralPath $Exe -Destination $tmpExe -Force
    if (Test-Path $Zon) { Copy-Item -LiteralPath $Zon -Destination (Join-Path $tmp "selftest.zon") -Force }
    $copied = $true
    Say ("  副本目录 : " + $tmp)
  } catch {
    Say ("  [!] 复制 exe 失败（杀软拦了？）：" + $_.Exception.Message)
  }

  if ($copied) {
    $spare = @()
    $port = $PortBase
    while ($spare.Count -lt 2 -and $port -lt ($PortBase + 400)) {
      if ($port -ne 12401 -and $port -ne 20501 -and -not (TestPortListening $port)) { $spare += $port }
      $port = $port + 1
    }
    if ($spare.Count -lt 2) {
      Say "  [!] 找不到两个空闲端口，跳过自检"
    } else {
      Say ("  自检端口 : " + $spare[0] + " / " + $spare[1] + "（不是 12401/20501）")

      $vOut = Join-Path $tmp "v.out"
      $vErr = Join-Path $tmp "v.err"
      try {
        $vp = Start-Process -FilePath $tmpExe -ArgumentList @("version") -WorkingDirectory $tmp -RedirectStandardOutput $vOut -RedirectStandardError $vErr -PassThru -WindowStyle Hidden
        $exited = $vp.WaitForExit(6000)
        if (-not $exited) { Stop-Process -Id $vp.Id -Force -ErrorAction SilentlyContinue }
        $vt = ""
        if (Test-Path $vOut) { $vt += ((Get-Content -LiteralPath $vOut -Raw)) }
        if (Test-Path $vErr) { $vt += ((Get-Content -LiteralPath $vErr -Raw)) }
        Say ("  9.1 exe 能运行 : 已退出=" + $exited + "  版本输出=" + ([string]$vt).Trim())
      } catch {
        Say ("  9.1 exe 起不来（可能被杀软拦了）：" + $_.Exception.Message)
      }

      $sOut = Join-Path $tmp "s.out"
      $sErr = Join-Path $tmp "s.err"
      $argList = @(
        "serve",
        "--config-path=selftest.zon",
        ("--http-listen-address=127.0.0.1:" + $spare[0]),
        ("--gate-listen-address=127.0.0.1:" + $spare[1]),
        "--storage-path=storage"
      )
      $sp = Start-Process -FilePath $tmpExe -ArgumentList $argList -WorkingDirectory $tmp -RedirectStandardOutput $sOut -RedirectStandardError $sErr -PassThru -WindowStyle Hidden
      $ok = $false
      $i = 0
      while ($i -lt 16) {
        Start-Sleep -Milliseconds 500
        $i = $i + 1
        if (TestPortListening $spare[0]) { $ok = $true; break }
        if ($sp.HasExited) { break }
      }
      $errText = ""
      if (Test-Path $sErr) { $errText = (Get-Content -LiteralPath $sErr -Raw) }
      $outText = ""
      if (Test-Path $sOut) { $outText = (Get-Content -LiteralPath $sOut -Raw) }
      $selfExited = $sp.HasExited
      if (-not $selfExited) { Stop-Process -Id $sp.Id -Force -ErrorAction SilentlyContinue }
      Start-Sleep -Milliseconds 300
      Say ("  9.2 自检服务端监听上了 : " + $ok + "（它自己退出了=" + $selfExited + "；True = 起不来就退出）")
      if (([string]$outText).Trim() -ne "") { Say ("      stdout: " + ([string]$outText).Trim()) }
      if (([string]$errText).Trim() -ne "") {
        Say "      stderr（这就是原因）:"
        $segs = [regex]::Split(([string]$errText), "\r?\n")
        foreach ($line in $segs) { if ($line.Trim() -ne "") { Say ("        " + $line) } }
      }

      # ---- 9.3 复刻朋友的启动链：WMI 隐藏窗口 -> cmd.exe /c cd ... & exe serve >> out 2>> err ----
      Say "  9.3 复刻启动器的隐藏窗口链（WMI + cmd.exe + 输出重定向）："
      $Q2 = [char]34
      $outP = Join-Path $tmp "chain.out"
      $errP = Join-Path $tmp "chain.err"
      $cmdline = ("cmd.exe /c cd /d " + $Q2 + $tmp + $Q2 + " & " + $Q2 + $tmpExe + $Q2 +
        " serve --config-path=selftest.zon" +
        " --http-listen-address=127.0.0.1:" + $spare[0] +
        " --gate-listen-address=127.0.0.1:" + $spare[1] +
        " --storage-path=storage >> " + $Q2 + $outP + $Q2 + " 2>> " + $Q2 + $errP + $Q2)
      $chainPid = 0
      try {
        $mc3 = [System.Management.ManagementClass]::new("Win32_ProcessStartup")
        $si3 = $mc3.CreateInstance()
        $si3["ShowWindow"] = 0
        $pc3 = [System.Management.ManagementClass]::new("Win32_Process")
        $in3 = $pc3.GetMethodParameters("Create")
        $in3["CommandLine"] = $cmdline
        $in3["CurrentDirectory"] = $tmp
        $in3["ProcessStartupInformation"] = $si3
        $res3 = $pc3.InvokeMethod("Create", $in3, $null)
        $chainPid = [int]$res3["ProcessId"]
        Say ("      WMI 起进程：rv=" + $res3["ReturnValue"] + "  pid=" + $chainPid + "（这个 pid 是外层 cmd.exe，不是 cecilia）")
      } catch {
        Say ("      [!] WMI 起进程失败: " + $_.Exception.Message)
      }
      if ($chainPid -ne 0) {
        $chainOk = $false
        $j = 0
        while ($j -lt 14) {
          Start-Sleep -Milliseconds 700
          $j = $j + 1
          if (TestPortListening $spare[0]) { $chainOk = $true; break }
          $cp = Get-CimInstance Win32_Process -Filter ("Name='cc_selftest.exe'") -ErrorAction SilentlyContinue
          if (-not $cp) { break }
        }
        $chainErr = ""
        if (Test-Path $errP) { $chainErr = (Get-Content -LiteralPath $errP -Raw) }
        Say ("      结果：端口监听=" + $chainOk)
        if (([string]$chainErr).Trim() -ne "") {
          Say "      它的日志（chain.err）:"
          $segs2 = [regex]::Split(([string]$chainErr), "\r?\n")
          foreach ($line2 in $segs2) { if ($line2.Trim() -ne "") { Say ("        " + $line2) } }
        } else {
          Say "      chain.err 是空的 —— 说明那个隐藏 cmd.exe 连 cecilia.exe 都没跑起来（目录/盘符/权限）"
        }
        if (-not $chainOk) {
          Say "      -> ★ 这就是你朋友那个现象：启动器打印「cecilia started, pid XXX」但端口永远不监听"
          Say "         原因在 chain.err；它是空的就说明隐藏子进程压根没跑起 exe"
        }
        Get-CimInstance Win32_Process -Filter ("Name='cc_selftest.exe'") -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 300
      }

      if ($ok) {
        Say "      -> exe 和配置本身没问题，这台机器能跑起来。问题在「端口 / 启动方式 / 客户端 / 存档」那一头"
        Say "         ★ 真启动时，启动器必须 cd 到【有 cecilia.zon 的那个目录】再跑 cecilia.exe serve —— 换目录就等于换配置"
      } else {
        Say "      -> exe 在隔离环境里也起不来：上面 stderr 就是根因，照着它修"
      }
      try { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue } catch { }
    }
  }
}

# ---------------------------------------------------------------- 10. 结论
Head "10. 一句话结论"
$p1 = GetListenOwner 12401
$p2 = GetListenOwner 20501
if ($p1 -eq 0 -and $p2 -eq 0) {
  Say "  现在 12401 / 20501 都没人听 —— 服务端没在跑（或起不来）。"
} else {
  Say "  现在 12401 / 20501 有程序在听（见第 3 节），是别人的还是你自己的，看那两行的 exe 路径。"
}
Say "  先看第 5 节的日志尾巴；第 6/7/8 节标了 [!] 的都是能直接照做的修法。"
Say ""
Say "  把这份报告发回来就行。"

# --------------------------------------------------------------- 写报告文件
$reportPath = $OutFile
if (-not $reportPath) { $reportPath = Join-Path $Root "diag_report.txt" }
try {
  Set-Content -LiteralPath $reportPath -Value $script:Report -Encoding UTF8
} catch {
  $reportPath = Join-Path $env:TEMP "diag_report.txt"
  try { Set-Content -LiteralPath $reportPath -Value $script:Report -Encoding UTF8 } catch { $reportPath = "" }
}
Write-Host ""
if ($reportPath -ne "") { Write-Host ("报告已保存: " + $reportPath) } else { Write-Host "报告保存失败，请直接复制上面的输出" }
