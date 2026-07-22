# 运行并记录 ARTIFEX PostgreSQL 备份。
# 供 Windows 任务计划程序调用；数据库密码只从 backend/.env 读取。
[CmdletBinding()]
param(
    [string]$BackendDirectory,
    [string]$PostgresBin,
    [string]$BackupDirectory,
    [string]$LogDirectory,
    [ValidateRange(1, 36500)]
    [int]$RetentionDays = 30,
    [ValidateRange(1, 36500)]
    [int]$LogRetentionDays = 30,
    [ValidateRange(60, 86400)]
    [int]$TimeoutSeconds = 7200,
    [switch]$ValidateOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryDirectory = Split-Path $PSScriptRoot -Parent
$workspaceDirectory = Split-Path $repositoryDirectory -Parent
if ([string]::IsNullOrWhiteSpace($BackendDirectory)) {
    $BackendDirectory = Join-Path $repositoryDirectory 'backend'
}
if ([string]::IsNullOrWhiteSpace($BackupDirectory)) {
    $BackupDirectory = Join-Path $workspaceDirectory 'backups\postgres'
}
if ([string]::IsNullOrWhiteSpace($LogDirectory)) {
    $LogDirectory = Join-Path $workspaceDirectory 'backups\logs'
}

function Resolve-RequiredFile {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path,
        [Parameter(Mandatory = $true)]
        [string]$Description
    )

    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue
    if ($null -eq $resolved -or -not (Test-Path -LiteralPath $resolved.Path -PathType Leaf)) {
        throw "$Description 不存在：$Path"
    }
    return $resolved.Path
}

function Resolve-PostgresClientDirectory {
    param([string]$RequestedDirectory)

    if ($RequestedDirectory) {
        $resolvedDirectory = Resolve-Path -LiteralPath $RequestedDirectory -ErrorAction SilentlyContinue
        if ($null -eq $resolvedDirectory -or
            -not (Test-Path -LiteralPath $resolvedDirectory.Path -PathType Container)) {
            throw "PostgreSQL 客户端目录不存在：$RequestedDirectory"
        }
        $directory = $resolvedDirectory.Path
    } else {
        $pgDumpCommand = Get-Command 'pg_dump.exe' -CommandType Application -ErrorAction SilentlyContinue
        $pgRestoreCommand = Get-Command 'pg_restore.exe' -CommandType Application -ErrorAction SilentlyContinue
        if ($null -eq $pgDumpCommand -or $null -eq $pgRestoreCommand) {
            throw '未找到 pg_dump.exe 和 pg_restore.exe；请安装与服务器主版本兼容的 PostgreSQL 客户端，或通过 -PostgresBin 指定其 bin 目录。'
        }
        $dumpDirectory = Split-Path $pgDumpCommand.Source -Parent
        $restoreDirectory = Split-Path $pgRestoreCommand.Source -Parent
        if ($dumpDirectory -ne $restoreDirectory) {
            throw "pg_dump.exe 与 pg_restore.exe 不在同一目录：$dumpDirectory；$restoreDirectory"
        }
        $directory = $dumpDirectory
    }

    Resolve-RequiredFile -Path (Join-Path $directory 'pg_dump.exe') -Description 'pg_dump.exe' | Out-Null
    Resolve-RequiredFile -Path (Join-Path $directory 'pg_restore.exe') -Description 'pg_restore.exe' | Out-Null
    return $directory
}

$backend = (Resolve-Path -LiteralPath $BackendDirectory -ErrorAction Stop).Path
$python = Resolve-RequiredFile `
    -Path (Join-Path $backend '.venv\Scripts\python.exe') `
    -Description '后端虚拟环境 Python'
$backupTool = Resolve-RequiredFile `
    -Path (Join-Path $backend 'tools\backup_postgres.py') `
    -Description 'PostgreSQL 备份工具'
$envFile = Resolve-RequiredFile `
    -Path (Join-Path $backend '.env') `
    -Description '后端环境变量文件'
$postgresClientDirectory = Resolve-PostgresClientDirectory -RequestedDirectory $PostgresBin

$env:PATH = "$postgresClientDirectory;$env:PATH"
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

& (Join-Path $postgresClientDirectory 'pg_dump.exe') --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "无法执行 $postgresClientDirectory\pg_dump.exe"
}
& $python -c 'import psycopg, pydantic_settings' | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw '后端虚拟环境缺少备份工具依赖，请先在 backend 目录执行 uv sync --dev。'
}

if ($ValidateOnly) {
    Write-Output 'PostgreSQL 定时备份运行环境检查通过。'
    Write-Output "后端目录：$backend"
    Write-Output "PostgreSQL 客户端：$postgresClientDirectory"
    Write-Output "备份目录：$BackupDirectory"
    Write-Output "日志目录：$LogDirectory"
    exit 0
}

New-Item -ItemType Directory -Force -Path $BackupDirectory | Out-Null
New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$resolvedBackupDirectory = (Resolve-Path -LiteralPath $BackupDirectory -ErrorAction Stop).Path
$resolvedLogDirectory = (Resolve-Path -LiteralPath $LogDirectory -ErrorAction Stop).Path

$lockPath = Join-Path $resolvedLogDirectory 'postgres-backup.lock'
try {
    $lockStream = [System.IO.File]::Open(
        $lockPath,
        [System.IO.FileMode]::OpenOrCreate,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None
    )
} catch [System.IO.IOException] {
    throw "已有 PostgreSQL 备份任务正在运行，无法获取锁：$lockPath"
}

$startedAt = Get-Date
$timestamp = $startedAt.ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$logFile = Join-Path $resolvedLogDirectory "postgres-backup-$timestamp.log"
$exitCode = 1

try {
    @(
        "开始时间：$($startedAt.ToString('o'))"
        "执行账户：$([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)"
        "备份目录：$resolvedBackupDirectory"
        "PostgreSQL 客户端：$postgresClientDirectory"
    ) | Set-Content -LiteralPath $logFile -Encoding UTF8

    $arguments = @(
        $backupTool,
        '--env-file', $envFile,
        '--output-dir', $resolvedBackupDirectory,
        '--tool', 'native',
        '--reason', 'daily',
        '--retention-days', $RetentionDays,
        '--timeout-seconds', $TimeoutSeconds
    )

    & $python @arguments 2>&1 | ForEach-Object {
        $line = [string]$_
        Write-Output $line
        Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    }
    $exitCode = $LASTEXITCODE

    $completedAt = Get-Date
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value @(
        "结束时间：$($completedAt.ToString('o'))"
        "退出码：$exitCode"
    )

    if ($exitCode -ne 0) {
        throw "PostgreSQL 备份失败，退出码为 $exitCode；日志：$logFile"
    }

    $logCutoff = (Get-Date).AddDays(-$LogRetentionDays)
    Get-ChildItem -LiteralPath $resolvedLogDirectory -Filter 'postgres-backup-*.log' -File |
        Where-Object { $_.LastWriteTime -lt $logCutoff } |
        Remove-Item -Force

    Write-Output "PostgreSQL 备份成功；日志：$logFile"
} catch {
    $message = "定时备份运行失败：$($_.Exception.Message)"
    [Console]::Error.WriteLine($message)
    if (Test-Path -LiteralPath $logFile) {
        Add-Content -LiteralPath $logFile -Value $message -Encoding UTF8
    }
    $exitCode = 1
} finally {
    if ($null -ne $lockStream) {
        $lockStream.Dispose()
    }
}

exit $exitCode
