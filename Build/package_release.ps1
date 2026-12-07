# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

<#
.SYNOPSIS
    Build the release package uploaded to GitHub Releases.
    See Build/RELEASE_RULES.md before publishing.

.DESCRIPTION
    Stages the tracked files an attendee needs, generates the CycloneDX SBOM
    and the third-party license notices from the current environment, writes
    START_HERE.txt and a release manifest with a SHA-256 per file, zips the
    staging folder and writes the zip's SHA-256 beside it.

    Refuses a dirty working tree and a development (-dev) version, so a
    package always corresponds to a commit that can be tagged.

.EXAMPLE
    .\Build\package_release.ps1
    Packages the version declared in pyproject.toml.

.EXAMPLE
    .\Build\package_release.ps1 -ValidateOnly
    Lists what would be packaged without building anything.

.EXAMPLE
    .\Build\package_release.ps1 -AllowDevVersion -AllowDirtyTree
    Local test build of a development version. Never upload one of these.
#>

[CmdletBinding()]
param(
    [string]$OutputPath = "Dist\Releases",
    [string]$LargePerfmonSamplePath = "",
    [switch]$SkipLargePerfmonSamples,
    [switch]$ValidateOnly,
    [switch]$KeepStaging,
    [switch]$AllowDirtyTree,
    [switch]$AllowDevVersion
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$pyprojectPath = Join-Path $repoRoot "pyproject.toml"
$productName = "Master Class Diagnostics Workbench"
$packageStem = "Master-Class-Diagnostics-Workbench"

. (Join-Path $PSScriptRoot "package_perfmon_samples.ps1")

function Get-DeclaredVersion {
    $text = Get-Content -Raw -Encoding utf8 -LiteralPath $pyprojectPath
    $match = [regex]::Match($text, '(?m)^version\s*=\s*"([^"]+)"')
    if (-not $match.Success) {
        throw "Could not read project.version from $pyprojectPath"
    }
    $match.Groups[1].Value
}

function Get-RepoPython {
    $venv = Join-Path $repoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venv) { return $venv }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $python) { throw "Python was not found. Run the launcher once to create .venv." }
    $python.Source
}

function Test-IncludedTrackedFile {
    param([string]$RelativePath)

    $path = $RelativePath.Replace("\", "/")
    if ($path -match "(^|/)(LocalSamples/|SampleData/Large_Perfmon/)") { return $false }
    if ($path.EndsWith(".md", [StringComparison]::OrdinalIgnoreCase)) { return $false }
    if ($path.StartsWith("Docs/", [StringComparison]::OrdinalIgnoreCase)) {
        return $path.EndsWith(".pdf", [StringComparison]::OrdinalIgnoreCase)
    }
    $rootFiles = @("LICENSE", "NOTICE", "pyproject.toml", "requirements.txt", "uv.lock")
    if ($rootFiles -contains $path) { return $true }

    $prefixes = @("App/", "Get/", "Inject/", "Lib/", "Assets/", "Fonts/", "Templates/", "SampleData/", "Tasks and Analyses/", "Utilities/", "Launchers/")
    if (-not ($prefixes | Where-Object { $path.StartsWith($_) })) { return $false }
    if ($path -match '(^|/)sitecustomize\.py$') { return $true }
    if ($path -match '(^|/)__pycache__/') { return $false }
    return $true
}

function Remove-PackageDirectory {
    param([string]$Path, [string]$ParentPath)

    $parent = (Resolve-Path -LiteralPath $ParentPath).ProviderPath.TrimEnd('\')
    $target = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    if (-not $target.StartsWith("$parent\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing cleanup outside the staging parent: $target"
    }
    if (-not (Test-Path -LiteralPath $target)) { return }

    # Check ancestors and descendants without following directory junctions.
    $item = Get-Item -Force -LiteralPath $target
    if (-not $item.PSIsContainer) { throw "Cleanup target is not a directory: $target" }
    for ($ancestor = $item; $null -ne $ancestor; $ancestor = $ancestor.Parent) {
        if ($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing cleanup through a reparse point: $($ancestor.FullName)"
        }
    }
    $pending = New-Object 'Collections.Generic.Stack[string]'
    $pending.Push($target)
    while ($pending.Count -gt 0) {
        foreach ($child in Get-ChildItem -Force -LiteralPath $pending.Pop()) {
            if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Refusing cleanup of a tree containing a reparse point: $($child.FullName)"
            }
            if ($child.PSIsContainer) { $pending.Push($child.FullName) }
        }
    }
    $resolved = (Resolve-Path -LiteralPath $target).ProviderPath
    if (-not $resolved.StartsWith("$parent\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing cleanup outside the staging parent: $resolved"
    }
    Remove-Item -Recurse -Force -LiteralPath $resolved
}

$version = Get-DeclaredVersion
if ($version -match '[-+]' -and -not $ValidateOnly -and -not $AllowDevVersion) {
    throw "Refusing to package development version '$version'. Cut the release first."
}

$status = & git -C $repoRoot status --porcelain
if ($status -and -not $AllowDirtyTree -and -not $ValidateOnly) {
    throw "The working tree has uncommitted changes. Commit or stash them, or pass -AllowDirtyTree for a local test build."
}

$trackedFiles = & git -C $repoRoot ls-files
$includedFiles = @($trackedFiles | Where-Object { Test-IncludedTrackedFile $_ })

# The User Guide is named Product_Document_Version, so a new version needs only a rename.
$userGuidePdf = @($includedFiles | Where-Object { $_ -match '^Docs/User Guide/Master_Class_Workbench_User_Guide_[0-9]+(\.[0-9]+)*\.pdf$' })
if ($userGuidePdf.Count -ne 1) {
    throw "Expected one tracked User Guide PDF, found $($userGuidePdf.Count)."
}
$userGuidePdf = $userGuidePdf[0]
$userGuideStartHere = $userGuidePdf.Replace("/", "\")

$required = @(
    "LICENSE",
    "NOTICE",
    "requirements.txt",
    "uv.lock",
    $userGuidePdf,
    "Launchers/Run Diagnostics Workbench.cmd",
    "App/diagnostics_workbench_ui.py",
    "App/run_diagnostics.py",
    "Utilities/MXFillDBPerf.exe",
    "Templates/Diagnostics_Style_Template.docx"
)
foreach ($path in $required) {
    if ($includedFiles -notcontains $path) {
        throw "Required release file is not tracked or not included: $path"
    }
}

Write-Host "Product : $productName"
Write-Host "Version : $version"
Write-Host "Files   : $($includedFiles.Count) tracked files"
$largePerfmonFiles = @()
if (-not $SkipLargePerfmonSamples) {
    $largePerfmonFiles = @(Get-LargePerfmonSampleFiles -SourceDirectory $LargePerfmonSamplePath -ApplicationRoot $repoRoot)
    Write-Host "Large samples    : $($largePerfmonFiles.Count) BLG files for a separate download"
}

if ($ValidateOnly) {
    $includedFiles | ForEach-Object { Write-Host "  $_" }
    return
}

$outputRoot = Join-Path $repoRoot $OutputPath
New-Item -ItemType Directory -Force -Path $outputRoot | Out-Null
$packageName = "$packageStem-$version"
$tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).ProviderPath
$workRoot = Join-Path $tempRoot ("mc-" + [Guid]::NewGuid().ToString("N").Substring(0, 12))
$stagingPath = Join-Path $workRoot $packageName
$sbomEnv = Join-Path $workRoot "_sbom_env"
$zipPath = Join-Path $outputRoot "$packageName.zip"
$checksumPath = "$zipPath.sha256"
foreach ($relativePath in $includedFiles + @("START_HERE.txt", "sbom.cyclonedx.json", "THIRD_PARTY_NOTICES.txt", "release-manifest.json")) {
    $destination = [IO.Path]::GetFullPath((Join-Path $stagingPath $relativePath))
    if (-not $destination.StartsWith("$stagingPath\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Package file escapes the staging directory: $relativePath"
    }
    if ($destination.Length -ge 260 -or (Split-Path -Parent $destination).Length -ge 248) {
        throw "Staging path is too long for Windows PowerShell. Set TEMP to a shorter directory: $destination"
    }
}
foreach ($stale in @($zipPath, $checksumPath)) {
    if (Test-Path -LiteralPath $stale) {
        $item = Get-Item -Force -LiteralPath $stale
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing to replace a directory or reparse point: $stale"
        }
        Remove-Item -Force -LiteralPath $stale
    }
}
New-Item -ItemType Directory -Path $workRoot | Out-Null
$buildSucceeded = $false
try {
    New-Item -ItemType Directory -Force -Path $stagingPath | Out-Null

    foreach ($relativePath in $includedFiles) {
        $source = Join-Path $repoRoot $relativePath
        $destination = Join-Path $stagingPath $relativePath
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
        Copy-Item -LiteralPath $source -Destination $destination
        if ($destination -like "*.cmd") {
            # cmd.exe needs CRLF for goto labels. Enforce it whatever line endings
            # the working copy happens to have, and never write a BOM.
            $text = [IO.File]::ReadAllText($destination)
            $text = $text -replace "`r?`n", "`r`n"
            [IO.File]::WriteAllText($destination, $text, (New-Object Text.UTF8Encoding($false)))
        }
    }

    # SBOM and third-party notices describe exactly what the launcher installs:
    # a throwaway environment built from requirements.txt alone. The SBOM tools
    # stay in the repo's own environment and inspect that runtime environment,
    # so developer tools never leak into the inventory attendees receive.
    $toolPython = Get-RepoPython
    & $toolPython -c "import cyclonedx_py, piplicenses" 2>$null
    if ($LASTEXITCODE -ne 0) {
        & $toolPython -m pip install --quiet --disable-pip-version-check cyclonedx-bom pip-licenses
        if ($LASTEXITCODE -ne 0) { throw "Installing the SBOM tools failed (exit $LASTEXITCODE)" }
    }
    Write-Host "Building the runtime-only environment for the SBOM..."
    & $toolPython -m venv $sbomEnv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the SBOM environment (exit $LASTEXITCODE)" }
    $runtimePython = Join-Path $sbomEnv "Scripts\python.exe"
    & $runtimePython -m pip install --quiet --disable-pip-version-check -r (Join-Path $repoRoot "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Installing requirements.txt into the SBOM environment failed (exit $LASTEXITCODE)" }
    & $toolPython -m cyclonedx_py environment --of JSON -o (Join-Path $stagingPath "sbom.cyclonedx.json") $runtimePython
    if ($LASTEXITCODE -ne 0) { throw "cyclonedx-py failed (exit $LASTEXITCODE)" }
    # The notices are written from inside the runtime environment so the
    # inventory is exactly what the launcher installs. See the script's docstring
    # for why pip-licenses cannot be pointed at it from here.
    & $runtimePython (Join-Path $repoRoot "Build\third_party_notices.py") (Join-Path $stagingPath "THIRD_PARTY_NOTICES.txt") --ignore pip
    if ($LASTEXITCODE -ne 0) { throw "Writing the third-party notices failed (exit $LASTEXITCODE)" }
    Remove-PackageDirectory -Path $sbomEnv -ParentPath $workRoot

    $largePerfmonInstructions = ""
    if (-not $SkipLargePerfmonSamples) {
        $largePerfmonInstructions = "Optional large Perfmon samples are in Sample-Data-Perfmon-Large-$version.zip. Extract that ZIP beside this package. Select a BLG under SampleData/Large_Perfmon directly in the Perfmon module. The normal small sample stays separate."
    }

    $startHere = @"
$productName $version

1. Extract the full package to a writable local folder.
2. Install uv before starting the app. Run this command in PowerShell.
   winget install --id=astral-sh.uv -e
   Reopen PowerShell and run uv --version. The launcher uses uv.lock to
   install the package versions for this release. uv can download
   Python 3.12 or newer if needed.
3. Double-click Launchers\Run Diagnostics Workbench.cmd. Try SampleData\BigFix Master Class 2026
   on the Folders step.
4. For setup help, see the Installation Checklist near the front of
   $userGuideStartHere.

Windows may block the .cmd launcher because it was downloaded from the Internet.
If it will not run, right-click the .cmd file and select Properties. On the
General tab, tick the Unblock box at the bottom, then click OK. Run the launcher
again. If Unblock is not shown, no change is needed. See the User Guide for the
file Properties screenshot.

$largePerfmonInstructions

Release notes are at https://github.com/dmccalla/BigFix-Master-Class-2026/releases/tag/v$version.
The software bill of materials is sbom.cyclonedx.json and the license
inventory is THIRD_PARTY_NOTICES.txt.
"@
    [IO.File]::WriteAllText((Join-Path $stagingPath "START_HERE.txt"), $startHere, (New-Object Text.UTF8Encoding($false)))

    $sourceCommit = (& git -C $repoRoot rev-parse HEAD).Trim()
    $manifestFiles = @(
        Get-ChildItem -Recurse -File -LiteralPath $stagingPath |
            Sort-Object FullName |
            ForEach-Object {
                [ordered]@{
                    path = $_.FullName.Substring($stagingPath.Length + 1).Replace("\", "/")
                    bytes = $_.Length
                    sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLowerInvariant()
                }
            }
    )
    $manifest = [ordered]@{
        product = $productName
        version = $version
        source_commit = $sourceCommit
        created_utc = [DateTime]::UtcNow.ToString("o")
        files = $manifestFiles
    }
    [IO.File]::WriteAllText((Join-Path $stagingPath "release-manifest.json"), ($manifest | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding($false)))

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($stagingPath, $zipPath, [IO.Compression.CompressionLevel]::Optimal, $false)
    $zipHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText($checksumPath, "$zipHash  $([IO.Path]::GetFileName($zipPath))`n", (New-Object Text.UTF8Encoding($false)))
    if (-not $SkipLargePerfmonSamples) {
        New-LargePerfmonSampleArchive -Files $largePerfmonFiles -OutputDirectory $outputRoot -Version $version -ProductName $productName -SourceCommit $sourceCommit -ArchiveRoot "SampleData/Large_Perfmon"
    }

    $buildSucceeded = $true

} finally {
    # Preserve the build error if conservative cleanup also refuses a path.
    try {
        if ($KeepStaging) {
            Remove-PackageDirectory -Path $sbomEnv -ParentPath $workRoot
            Write-Host "Staging folder  : $stagingPath"
        } else {
            Remove-PackageDirectory -Path $workRoot -ParentPath $tempRoot
        }
    } catch {
        if ($buildSucceeded) { throw }
        Write-Warning "Staging cleanup failed: $_"
    }
}

Write-Host "Release archive : $zipPath"
Write-Host "SHA-256 file    : $checksumPath"
