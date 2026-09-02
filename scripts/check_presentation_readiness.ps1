[CmdletBinding()]
param(
    [string]$RealDatasetDir = "",
    [string]$AcceptanceReportPath = "",
    [string]$CoverageReportPath = "",
    [switch]$Strict
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = [System.IO.Path]::GetFullPath((Join-Path $scriptDir ".."))
$checks = [System.Collections.Generic.List[object]]::new()

function Add-ReadinessCheck {
    param(
        [string]$Area,
        [string]$Requirement,
        [string]$Status,
        [string]$Evidence,
        [string]$NextAction
    )

    $checks.Add([pscustomobject]@{
        Area = $Area
        Requirement = $Requirement
        Status = $Status
        Evidence = $Evidence
        NextAction = $NextAction
    })
}

function Get-RepoPath {
    param([string]$RelativePath)
    return Join-Path $repoRoot $RelativePath
}

$requiredFiles = @(
    "docs/evaluation/xh-202621-acceptance-test-plan.md",
    "docs/evaluation/current-implementation-status.md",
    "backend/tools/run_xh202621_acceptance.py",
    "backend/tools/prepare_xh202621_real_acceptance_data.py",
    "backend/tools/evaluate.py",
    "data/gold/competition_acceptance_v1/role_graph_cases.json",
    "frontend/public/artifex-agent-mark.png",
    "frontend/public/artifex-hammer-mark-transparent.png"
)

$missingFiles = @($requiredFiles | Where-Object { -not (Test-Path -LiteralPath (Get-RepoPath $_)) })
if ($missingFiles.Count -eq 0) {
    Add-ReadinessCheck "基础材料" "赛题验收、评估器、图谱案例和品牌资产" "READY" "关键文件均存在" "保持版本与提交材料一致"
} else {
    Add-ReadinessCheck "基础材料" "赛题验收、评估器、图谱案例和品牌资产" "BLOCKED" ($missingFiles -join ", ") "补齐缺失文件"
}

$publicManifestPath = Get-RepoPath "data/gold/competition_acceptance_v1/manifest.json"
if (Test-Path -LiteralPath $publicManifestPath) {
    $publicManifest = Get-Content -Raw -LiteralPath $publicManifestPath | ConvertFrom-Json
    $counts = $publicManifest.counts
    $countSummary = "JD={0}; Resume={1}; Matching={2}; Graph={3}" -f $counts.jd_cases, $counts.resume_cases, $counts.matching_cases, $counts.role_graph_cases
    $countsReady = ($counts.jd_cases -ge 100 -and $counts.resume_cases -ge 100 -and $counts.matching_cases -ge 100 -and $counts.role_graph_cases -ge 2)
    if ($countsReady) {
        Add-ReadinessCheck "评分机制" "公开合成回归包规模" "MECHANISM" $countSummary "只用于证明评分器和结构，不能写成模型成绩"
    } else {
        Add-ReadinessCheck "评分机制" "公开合成回归包规模" "BLOCKED" $countSummary "修复回归包数量或清单"
    }
} else {
    Add-ReadinessCheck "评分机制" "公开合成回归包规模" "BLOCKED" "manifest.json 不存在" "重新生成并冻结公开回归包"
}

if ($RealDatasetDir) {
    $realManifestPath = Join-Path $RealDatasetDir "manifest.json"
    if (Test-Path -LiteralPath $realManifestPath) {
        $realManifest = Get-Content -Raw -LiteralPath $realManifestPath | ConvertFrom-Json
        $realCounts = $realManifest.counts
        $realCountSummary = if ($realCounts) {
            "JD={0}; Resume={1}; Matching={2}" -f $realCounts.jd_cases, $realCounts.resume_cases, $realCounts.matching_cases
        } else {
            "真实 manifest 已存在；请核对字段"
        }
        Add-ReadinessCheck "正式数据" "冻结真实验收包" "READY" $realCountSummary "运行前再次核对哈希和 metric_readiness"
    } else {
        Add-ReadinessCheck "正式数据" "冻结真实验收包" "BLOCKED" $realManifestPath "传入正确目录或重新准备真实验收包"
    }
} else {
    Add-ReadinessCheck "正式数据" "冻结真实验收包" "BLOCKED" "未传入 -RealDatasetDir" "传入仓库外真实验收包目录"
}

if (-not $AcceptanceReportPath) {
    $AcceptanceReportPath = Get-RepoPath "artifacts/reports/xh-202621-acceptance-run.final.json"
}
if (Test-Path -LiteralPath $AcceptanceReportPath) {
    Add-ReadinessCheck "实用价值" "120/100/100 正式锁定评分报告" "VERIFY" $AcceptanceReportPath "人工核对三项分别 >=90%、95% CI、失败样例与哈希"
} else {
    Add-ReadinessCheck "实用价值" "120/100/100 正式锁定评分报告" "BLOCKED" $AcceptanceReportPath "完成正式推理、锁定预测并运行评分器"
}

if ($CoverageReportPath -and (Test-Path -LiteralPath $CoverageReportPath)) {
    Add-ReadinessCheck "工程交付" "整体单元测试覆盖率 >=60%" "VERIFY" $CoverageReportPath "核对统计范围与最终百分比"
} else {
    $coverageCandidates = @(
        (Get-RepoPath "backend/coverage.xml"),
        (Get-RepoPath "backend/htmlcov/index.html"),
        (Get-RepoPath "frontend/coverage/coverage-summary.json")
    )
    $foundCoverage = @($coverageCandidates | Where-Object { Test-Path -LiteralPath $_ })
    if ($foundCoverage.Count -gt 0) {
        Add-ReadinessCheck "工程交付" "整体单元测试覆盖率 >=60%" "VERIFY" ($foundCoverage -join ", ") "确认前后端合并口径满足赛题要求"
    } else {
        Add-ReadinessCheck "工程交付" "整体单元测试覆盖率 >=60%" "BLOCKED" "未发现最终覆盖率报告" "生成最终覆盖率报告；测试数量不能替代覆盖率"
    }
}

$screenshotPaths = @(
    (Get-RepoPath "docs/ui-migration/current/TaskWorkbenchPage-current-1440x900.png"),
    (Get-RepoPath "docs/ui-migration/current/JobsPage-current-1440x900.png")
)
$screenshotCount = @($screenshotPaths | Where-Object { Test-Path -LiteralPath $_ }).Count
Add-ReadinessCheck "用户体验" "无错误态 16:9 产品截图" "MANUAL" "现有关键截图 $screenshotCount/2；已知包含错误状态" "在稳定演示环境重拍 6-8 组关键画面"

$presentationCandidates = @(Get-ChildItem -LiteralPath (Get-RepoPath "artifacts") -Recurse -File -Filter "*.pptx" -ErrorAction SilentlyContinue)
if ($presentationCandidates.Count -gt 0) {
    Add-ReadinessCheck "提交物" "正式 PPTX" "VERIFY" ($presentationCandidates[0].FullName) "逐页渲染并检查重叠、溢出、来源备注"
} else {
    Add-ReadinessCheck "提交物" "正式 PPTX" "BLOCKED" "未发现 artifacts 下的 PPTX" "按 100 分证据矩阵生成正式 deck"
}

$videoCandidates = @(Get-ChildItem -LiteralPath (Get-RepoPath "artifacts") -Recurse -File -Include "*.mp4","*.mov" -ErrorAction SilentlyContinue)
if ($videoCandidates.Count -gt 0) {
    Add-ReadinessCheck "提交物" "10 分钟以内演示视频" "VERIFY" ($videoCandidates[0].FullName) "核对时长、清晰度、隐私和指标一致性"
} else {
    Add-ReadinessCheck "提交物" "10 分钟以内演示视频" "BLOCKED" "未发现 artifacts 下的视频" "按取证清单录制并压缩到 10 分钟以内"
}

$checks | Format-Table -AutoSize -Wrap

$blocked = @($checks | Where-Object { $_.Status -eq "BLOCKED" })
Write-Output ""
Write-Output ("Readiness summary: {0} checks, {1} blocked." -f $checks.Count, $blocked.Count)
if ($Strict -and $blocked.Count -gt 0) {
    exit 2
}

