#盘子工坊：cecilia 配置路径诊断。只读检查；唯一写入是本脚本旁的报告。
param(
 [string]$ServerRoot,
 [string]$WorkshopRoot,
 [string]$LaunchDir
)

function Clean-Input([string]$Value) { $Value.Trim().Trim('"') }
if (-not $PSBoundParameters.ContainsKey('ServerRoot')) {
 $ServerRoot = Read-Host '粘贴 defaults 的上一级目录（例如 D:\zzz\zinni）'
}
if (-not $PSBoundParameters.ContainsKey('WorkshopRoot')) {
 $WorkshopRoot = Read-Host '粘贴工坊「路径 → 当前生效 → remielle」的目录（不知道可回车）'
}
if (-not $PSBoundParameters.ContainsKey('LaunchDir')) {
 $LaunchDir = Read-Host '服务端启动命令的工作目录（不是 EXE 路径；不知道请直接回车）'
}
$ServerRoot = Clean-Input $ServerRoot
$WorkshopRoot = Clean-Input $WorkshopRoot
$LaunchDir = Clean-Input $LaunchDir

$report = New-Object 'System.Collections.Generic.List[string]'
function Say([string]$Line) { $report.Add($Line) }
function Show-File([string]$Path) {
 try {
 $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
 if ($item.PSIsContainer) { Say (' [是目录，不是文件] ' + $item.FullName); return }
 $line = ' [存在] {0} | {1} 字节 | 修改时间 UTC {2:u}' -f $item.FullName,$item.Length,$item.LastWriteTimeUtc
 if ($item.Extension -ieq '.zon') {
 try { $line += ' | SHA256 ' + (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256 -ErrorAction Stop).Hash }
 catch { $line += ' | 无法计算哈希' }
 }
 Say $line
 } catch [System.Management.Automation.ItemNotFoundException] {
 Say (' [未找到] ' + $Path)
 } catch { Say (' [无法检查] ' + $Path + ' | ' + $_.FullyQualifiedErrorId) }
}
function Show-Directory([string]$Label, [string]$Dir, [switch]$IncludeDefaults) {
 Say ''
 Say ('=== ' + $Label + ' ===')
 if (-not $Dir) { Say ' 未提供'; return }
 Say ('目录：' + $Dir)
 foreach ($name in @('cecilia.exe','cecilia.zon','cecilia.zon.txt','cecilia.zon.bak','remielle.zon')) {
 Show-File ([IO.Path]::Combine($Dir,$name))
 }
 if ($IncludeDefaults) {
 Show-File ([IO.Path]::Combine($Dir,'defaults\cecilia.zon'))
 foreach ($sub in @('zig-out','zig-out\bin','out','out\bin')) {
 foreach ($name in @('cecilia.exe','cecilia.zon','cecilia.zon.txt','cecilia.zon.bak')) {
 Show-File ([IO.Path]::Combine($Dir,$sub,$name))
 }
 }
 }
}

Say '盘子工坊：cecilia 配置定位报告 v1'
Say ('采集时间 UTC：' + [DateTime]::UtcNow.ToString('u'))
Say '只列路径、文件属性和 ZON 哈希；不导出配置内容或完整进程命令行。'
Show-Directory '1. 图片中的服务端根目录及候选配置' $ServerRoot -IncludeDefaults
Show-Directory '2. 工坊当前识别的服务端根目录' $WorkshopRoot
Show-Directory '3. 启动工作目录（用户提供）' $LaunchDir

Say ''
Say '===4. 正在运行的 cecilia.exe（不启动、不停止） ==='
try {
 $processes = @(Get-CimInstance Win32_Process -Filter "Name = 'cecilia.exe'" -ErrorAction Stop)
 if (-not $processes.Count) { Say ' 未发现进程；无需为诊断专门启动服务端。' }
 foreach ($proc in $processes) {
 Say (' PID {0} | EXE: {1}' -f $proc.ProcessId,$proc.ExecutablePath)
 if (-not $proc.CommandLine) { Say ' 无权读取启动参数，不能判断配置覆盖。'; continue }
 #只提取配置参数；支持整参数或等号右侧加引号。
 $matches = [regex]::Matches($proc.CommandLine, '(?<!\S)(?:"--config-path=([^"]*)"|--config-path="([^"]*)"|--config-path=([^\s"]+))(?=\s|$)')
 $cfg = 'cecilia.zon'
 if ($matches.Count) {
 $last = $matches[$matches.Count -1]
 $cfg = ($last.Groups | Select-Object -Skip 1 | Where-Object Success | Select-Object -First 1).Value
 Say (' 显式 --config-path= ' + $cfg)
 if (-not $cfg) { Say ' 配置参数为空，无法确定目标。'; continue }
 } elseif ($proc.CommandLine -match '--config-path') {
 Say '发现配置参数字样，但不是可识别的 --config-path=路径形式；请核对启动脚本。'
 continue
 } else { Say ' 没有显式配置参数；默认在启动工作目录找 cecilia.zon。' }
 if ($cfg -match '^(?:[A-Za-z]:[\\/]|\\\\)') { Show-File $cfg }
 elseif ($LaunchDir -and $processes.Count -eq 1 -and -not [IO.Path]::IsPathRooted($cfg)) {
 Say '下面按手填工作目录推算，并非从进程读取：'
 Show-File ([IO.Path]::Combine($LaunchDir,$cfg))
 } else { Say ' 无法从进程列表确定工作目录；请同时提供启动方式。' }
 }
} catch { Say ('进程查询失败：' + $_.FullyQualifiedErrorId) }

Say ''
Say '提示：仅凭 EXE位置或文件存在，不能断定运行中的进程读了哪份配置。'
Say '回传前可打码个人路径部分，但请保留 defaults / zig-out / out 等相对目录。'
$outFile = Join-Path $PSScriptRoot 'cecilia_zon_report.txt'
$report | Set-Content -LiteralPath $outFile -Encoding UTF8 -ErrorAction Stop
Write-Host ('已生成报告：' + $outFile)
