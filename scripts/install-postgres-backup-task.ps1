# 为 ARTIFEX PostgreSQL 备份注册可在无人登录时运行的 Windows 计划任务。
# 任务账户密码仅传给 Windows 任务计划程序，不写入脚本、命令行或日志。
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [string]$TaskName = 'ARTIFEX PostgreSQL Daily Backup',
    [ValidatePattern('^(?:[01]\d|2[0-3]):[0-5]\d$')]
    [string]$DailyAt = '03:00',
    [Parameter(Mandatory = $true)]
    [string]$PostgresBin,
    [System.Management.Automation.PSCredential]$Credential,
    [string]$BackupDirectory,
    [string]$LogDirectory,
    [ValidateRange(1, 36500)]
    [int]$RetentionDays = 30,
    [ValidateRange(1, 36500)]
    [int]$LogRetentionDays = 30,
    [ValidateRange(60, 86400)]
    [int]$TimeoutSeconds = 7200,
    [switch]$SkipAclConfiguration,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryDirectory = Split-Path $PSScriptRoot -Parent
$workspaceDirectory = Split-Path $repositoryDirectory -Parent
if ([string]::IsNullOrWhiteSpace($BackupDirectory)) {
    $BackupDirectory = Join-Path $workspaceDirectory 'backups\postgres'
}
if ([string]::IsNullOrWhiteSpace($LogDirectory)) {
    $LogDirectory = Join-Path $workspaceDirectory 'backups\logs'
}

function Test-IsAdministrator {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [System.Security.Principal.WindowsPrincipal]::new($identity)
    return $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Add-PathAccessRule {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path,
        [Parameter(Mandatory = $true)]
        [string]$Account,
        [Parameter(Mandatory = $true)]
        [System.Security.AccessControl.FileSystemRights]$Rights,
        [switch]$Directory
    )

    $acl = Get-Acl -LiteralPath $Path
    if ($Directory) {
        $inheritance = [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
    } else {
        $inheritance = [System.Security.AccessControl.InheritanceFlags]::None
    }
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
        $Account,
        $Rights,
        $inheritance,
        [System.Security.AccessControl.PropagationFlags]::None,
        [System.Security.AccessControl.AccessControlType]::Allow
    )
    $acl.AddAccessRule($rule) | Out-Null
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Quote-TaskArgument {
    param([Parameter(Mandatory = $true)][string]$Value)

    if ($Value.Contains('"')) {
        throw "任务参数不能包含双引号：$Value"
    }
    return '"' + $Value + '"'
}

$runner = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'run-postgres-backup.ps1') -ErrorAction Stop).Path
$repository = (Resolve-Path -LiteralPath (Split-Path $PSScriptRoot -Parent) -ErrorAction Stop).Path
$backend = (Resolve-Path -LiteralPath (Join-Path $repository 'backend') -ErrorAction Stop).Path
$envFile = (Resolve-Path -LiteralPath (Join-Path $backend '.env') -ErrorAction Stop).Path
$resolvedPostgresBin = (Resolve-Path -LiteralPath $PostgresBin -ErrorAction Stop).Path

foreach ($client in @('pg_dump.exe', 'pg_restore.exe')) {
    $clientPath = Join-Path $resolvedPostgresBin $client
    if (-not (Test-Path -LiteralPath $clientPath -PathType Leaf)) {
        throw "PostgreSQL 客户端不存在：$clientPath"
    }
}

if (-not $WhatIfPreference -and -not (Test-IsAdministrator)) {
    throw '请在管理员 PowerShell 中运行此安装脚本；备份任务本身仍使用非管理员专用账户。'
}

$actionArguments = @(
    '-NoLogo',
    '-NoProfile',
    '-NonInteractive',
    '-WindowStyle', 'Hidden',
    '-ExecutionPolicy', 'Bypass',
    '-File', (Quote-TaskArgument $runner),
    '-PostgresBin', (Quote-TaskArgument $resolvedPostgresBin),
    '-BackupDirectory', (Quote-TaskArgument $BackupDirectory),
    '-LogDirectory', (Quote-TaskArgument $LogDirectory),
    '-RetentionDays', $RetentionDays,
    '-LogRetentionDays', $LogRetentionDays,
    '-TimeoutSeconds', $TimeoutSeconds
) -join ' '

$powerShell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$action = New-ScheduledTaskAction `
    -Execute $powerShell `
    -Argument $actionArguments `
    -WorkingDirectory $repository
$triggerTime = [DateTime]::Today.Add([TimeSpan]::ParseExact($DailyAt, 'hh\:mm', $null))
$trigger = New-ScheduledTaskTrigger -Daily -At $triggerTime
$executionLimitSeconds = [Math]::Max($TimeoutSeconds + 1800, 10800)
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::FromSeconds($executionLimitSeconds)) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 15) `
    -WakeToRun `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries

$description = "每天 $DailyAt 备份 ARTIFEX PostgreSQL；保留 $RetentionDays 天，失败后最多重试 3 次。"
$target = "Windows 计划任务 '$TaskName'"
if (-not $PSCmdlet.ShouldProcess($target, '配置目录权限并注册无人登录计划任务')) {
    Write-Output "预演完成：$description"
    Write-Output "执行脚本：$runner"
    Write-Output "PostgreSQL 客户端：$resolvedPostgresBin"
    exit 0
}

$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $existingTask -and -not $Force) {
    throw "计划任务已存在：$TaskName。确认需要更新后使用 -Force 重新运行。"
}

if ($null -eq $Credential) {
    $Credential = Get-Credential -Message '输入用于无人登录备份的专用非管理员账户凭据'
}
if ($null -eq $Credential) {
    throw '未提供任务账户凭据。'
}
$taskUser = $Credential.UserName

New-Item -ItemType Directory -Force -Path $BackupDirectory | Out-Null
New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$resolvedBackupDirectory = (Resolve-Path -LiteralPath $BackupDirectory -ErrorAction Stop).Path
$resolvedLogDirectory = (Resolve-Path -LiteralPath $LogDirectory -ErrorAction Stop).Path

if (-not $SkipAclConfiguration) {
    Add-PathAccessRule `
        -Path $backend `
        -Account $taskUser `
        -Rights ([System.Security.AccessControl.FileSystemRights]::ReadAndExecute) `
        -Directory
    Add-PathAccessRule `
        -Path $runner `
        -Account $taskUser `
        -Rights ([System.Security.AccessControl.FileSystemRights]::ReadAndExecute)
    Add-PathAccessRule `
        -Path $envFile `
        -Account $taskUser `
        -Rights ([System.Security.AccessControl.FileSystemRights]::Read)
    Add-PathAccessRule `
        -Path $resolvedBackupDirectory `
        -Account $taskUser `
        -Rights ([System.Security.AccessControl.FileSystemRights]::Modify) `
        -Directory
    Add-PathAccessRule `
        -Path $resolvedLogDirectory `
        -Account $taskUser `
        -Rights ([System.Security.AccessControl.FileSystemRights]::Modify) `
        -Directory
}

$passwordPointer = [IntPtr]::Zero
$plainPassword = $null
try {
    $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Credential.Password)
    $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
    $registrationParameters = @{
        TaskName = $TaskName
        Action = $action
        Trigger = $trigger
        Settings = $settings
        User = $taskUser
        Password = $plainPassword
        RunLevel = 'Limited'
        Description = $description
    }
    if ($Force) {
        $registrationParameters.Force = $true
    }
    Register-ScheduledTask @registrationParameters | Out-Null
} finally {
    $plainPassword = $null
    if ($passwordPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    }
}

$registeredTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
Write-Output "计划任务注册成功：$($registeredTask.TaskName)"
Write-Output "运行账户：$taskUser（无人登录时也可运行）"
Write-Output "下次运行时间：$((Get-ScheduledTaskInfo -TaskName $TaskName).NextRunTime)"
Write-Output "请执行 Start-ScheduledTask -TaskName $(Quote-TaskArgument $TaskName) 完成首次备份验证。"
