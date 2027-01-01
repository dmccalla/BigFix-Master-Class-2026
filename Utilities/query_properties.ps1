#!/usr/bin/env pwsh
# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# Standalone utility: retain this notice when copying this file outside the repository.
# See the LICENSE and NOTICE files in the project root for license text and attribution.

# query_properties.ps1
# Reads Client Performance XML, or captures it over the API in batches, and writes loop, Top 10, and UDP CSV files.
# Queries each analysis once and summarizes Top 10 rows in one pass.
param(
    [Alias("LoopInputXml")]
    [string]$LoopXml = "",
    [Alias("UdpInputXml")]
    [string]$UdpXml = "",
    [Alias("InputFile")]
    [string]$Top10Input = "",
    [string]$ApiQueryUrl = "",
    [Alias("OutputCsv")]
    [string]$OutputTop10Csv = ".\top10-query-results.csv",
    [Alias("UdpOutputCsv")]
    [string]$OutputUdpCsv = ".\udp-notification-results.csv",
    [Alias("LoopOutputCsv")]
    [string]$OutputLoopCsv = "",
    [string]$BigFixUsername = "",
    [string]$BigFixPassword = "",
    [string]$LogFile = ".\top10_script_execution.log",
    [int]$TopCount = 10,
    [int]$TimeoutSec = 120,
    [int]$QueryAttempts = 2,
    # Query large deployments in batches to avoid short responses.
    # Each batch is appended to the capture file.
    [string]$CaptureLoopXml = "",
    [string]$CaptureUdpXml = "",
    [string]$CaptureTop10Xml = "",
    [int]$BatchSize = 1000,
    # Optional relevance to limit the captured computers.
    # Leave blank to capture all computers.
    [string]$ComputerFilter = "",
    # Optional BES Computer Group name. When set and ComputerGroupId is blank, the
    # capture is limited to the group with that exact name. Group names can be
    # duplicated in BigFix, so ComputerGroupId is preferred whenever it is known.
    [string]$ComputerGroup = "",
    # Optional BES Computer Group ID. Preferred over ComputerGroup when set. The
    # ID is unique, so duplicate group names cannot route the capture to a
    # different group than the operator selected.
    [string]$ComputerGroupId = "",
    # Optional sidecar path for the collection scope. Defaults to a file next to
    # the Loop capture. The sidecar replaces the log line's role as scope record
    # so a later run in the same folder cannot overwrite the capture's identity
    # without replacing the capture itself.
    [string]$ScopeJson = "",
    [switch]$IgnoreCertificateErrors,
    [switch]$Quiet
)

# Validate $ComputerGroup and $ComputerGroupId defensively. The console rejects
# out-of-range values already; these guards keep a direct invocation safe too.
if ($null -eq $ComputerGroup) { $ComputerGroup = "" }
$ComputerGroup = ([string]$ComputerGroup).Trim()
if ($ComputerGroup.Length -gt 255) { throw "ComputerGroup exceeds 255 characters." }
if ($ComputerGroup -match '["<>\r\n]') { throw "ComputerGroup contains a character that cannot be passed to the action." }
if ($null -eq $ComputerGroupId) { $ComputerGroupId = "" }
$ComputerGroupId = ([string]$ComputerGroupId).Trim()
if ($ComputerGroupId -ne "" -and $ComputerGroupId -notmatch '^[1-9]\d{0,17}$') {
    throw "ComputerGroupId must be a positive integer. Received: $ComputerGroupId"
}

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Log($Message, $Level = "INFO") {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') [$Level] $Message"
    if (-not $Quiet) { Write-Host $line }
    try { Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8 } catch { }
}

function Fail($Message) { Log $Message "ERROR"; exit 1 }

function Err($ErrorRecord) {
    $m = $ErrorRecord.Exception.Message
    if ($ErrorRecord.Exception.InnerException) { $m += " | " + $ErrorRecord.Exception.InnerException.Message }
    $m
}

function BigFixQueryErrorMessage($Xml) {
    $node = $Xml.BESAPI.Query.Error
    if ($null -eq $node) { return "" }
    if ($node -is [System.Xml.XmlElement]) {
        $message = $node.InnerText
    } else {
        $message = "$node"
    }
    if ([string]::IsNullOrWhiteSpace($message)) {
        try { $message = $node.OuterXml } catch { }
    }
    if ([string]::IsNullOrWhiteSpace($message)) {
        $message = "BigFix returned an unspecified query error."
    }
    $message.Trim()
}

function TestBigFixDatabaseCompatibilityError($Message) {
    if ([string]::IsNullOrWhiteSpace($Message)) { return $false }
    $Message -match '(?is)database connection error:\s*database error:.*database version.*requires a database version'
}

function ClearIncompleteApiCapture() {
    foreach ($path in @(
        $CaptureLoopXml,
        $CaptureUdpXml,
        $CaptureTop10Xml,
        $OutputLoopCsv,
        $OutputUdpCsv,
        $OutputTop10Csv
    )) {
        if (-not [string]::IsNullOrWhiteSpace($path)) {
            Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        }
    }
}

function StopForBigFixDatabaseCompatibility($Purpose, $Message) {
    ClearIncompleteApiCapture
    Fail "BigFix server-side database compatibility error during $Purpose. No capture files were retained. This is not a client data or collector error. Confirm that every server-side BigFix component connected to the Enterprise database is compatible with the current platform level. Server response: $Message"
}

# Capture files may contain multiple XML documents, so scan answer elements.
$AnswerRegex = [regex]::new('<Answer\b[^>]*>(.*?)</Answer>', 'Singleline, Compiled')
# Parses one Top 10 row.
$Top10LineRegex = [regex]::new('^(?:\d+\s+\d+(?:\.\d+)?%\s+)?(?<sec>\d+(?:\.\d+)?):\s*(?<lookup>.+)$', 'Compiled')
# Splits a lookup into site, analysis id, and property.
$LookupRegex = [regex]::new('^(?<site>.+)\.(?<analysisId>\d+):(?<property>.+)$', 'Compiled')
# Splits a resolved property descriptor into fields.
$DescriptorRegex = [regex]::new('^Analysis Name=(?<an>.*) \| Display Name=(?<dn>.*) \| Name=(?<n>.*) \| Source Name=(?<sn>.*) \| Source ID=(?<sid>.*)$', 'Compiled')

# Reads answers from XML or plain text lines.
function ReadAnswers($Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { return @() }
    if (-not (Test-Path -LiteralPath $Path)) { Fail "Input file is missing: $Path" }
    $raw = Get-Content -Raw -LiteralPath $Path -ErrorAction Stop
    if ($null -eq $raw) { return @() }
    $found = $AnswerRegex.Matches($raw)
    $out = New-Object System.Collections.Generic.List[string]
    if ($found.Count -gt 0) {
        foreach ($m in $found) { $out.Add(([System.Net.WebUtility]::HtmlDecode($m.Groups[1].Value)).Trim()) }
        return $out
    }
    foreach ($line in ($raw -split "`r?`n")) {
        $t = $line.Trim()
        if ($t.Length) { $out.Add($t) }
    }
    $out
}

# Computer names can contain commas. Merge extra fields into the name.
function SplitAnswerFields($Line, $Expected) {
    $parts = @("$Line".Split(","))
    if ($parts.Count -le $Expected) { return $parts }
    $leadingCount = $parts.Count - $Expected + 1
    $merged = @((($parts | Select-Object -First $leadingCount) -join ",").Trim())
    $merged += @($parts | Select-Object -Skip $leadingCount)
    $merged
}

function JoinAnswerFieldSlice($Values, [int]$Start, [int]$End) {
    $items = New-Object System.Collections.Generic.List[string]
    for ($i = $Start; $i -le $End -and $i -lt $Values.Count; $i++) {
        if ($i -ge 0) { $items.Add("$($Values[$i])") }
    }
    (($items.ToArray()) -join ",").Trim()
}

function IsLoopMetricField($Value) {
    $text = "$Value".Trim()
    if (-not $text) { return $false }
    if ($text -match '^(?i:not reported|error)$') { return $true }
    if ($text -match '(?i)property does not exist|duplicates:|multiple results') { return $true }
    if ($text -match '^-?\d+(\.\d+)?$') { return $true }
    if ($text -match '^\d+:\d{1,2}(:\d{1,2}(\.\d+)?)?$') { return $true }
    return $false
}

function SplitLoopAnswerFields($Line) {
    $parts = @("$Line".Split(","))
    if ($parts.Count -eq 14) {
        return $parts
    }

    if ($parts.Count -lt 14) { return @() }

    $tailStart = $parts.Count - 10
    $middleEnd = $parts.Count - 11
    for ($i = 1; $i -lt $middleEnd; $i++) {
        if ((IsLoopMetricField $parts[$i]) -and (IsLoopMetricField $parts[$i + 1])) {
            return @(
                (JoinAnswerFieldSlice $parts 0 ($i - 1)),
                "$($parts[$i])".Trim(),
                "$($parts[$i + 1])".Trim(),
                (JoinAnswerFieldSlice $parts ($i + 2) $middleEnd),
                "$($parts[$tailStart])".Trim(),
                "$($parts[$tailStart + 1])".Trim(),
                "$($parts[$tailStart + 2])".Trim(),
                "$($parts[$tailStart + 3])".Trim(),
                "$($parts[$tailStart + 4])".Trim(),
                "$($parts[$tailStart + 5])".Trim(),
                "$($parts[$tailStart + 6])".Trim(),
                "$($parts[$tailStart + 7])".Trim(),
                "$($parts[$tailStart + 8])".Trim(),
                "$($parts[$tailStart + 9])".Trim()
            )
        }
    }

    return @(SplitAnswerFields $Line 14)
}

function BuildLoopFromAnswers($Answers, $OutputPath) {
    if ([string]::IsNullOrWhiteSpace($OutputPath)) { return }
    $columns = @(
        "Computer Name",
        "Platform Health Check - Maximum Cycle Minutes",
        "Platform Health Check - Average Cycle Minutes",
        "Platform Health Check - Last UDP Ping",
        "Platform Health Check - Receiving UDP Pings",
        "Platform Health Check - Command Polling Enabled",
        "Platform Health Check - Command Polling Minutes",
        "Platform Health Check - FastHashVerify Enabled",
        "Platform Health Check - FastHashVerify Work ms",
        "Platform Health Check - FastHashVerify Sleep ms",
        "Platform Health Check - Agent Multicore Scaling Enabled",
        "Platform Health Check - Agent CPU Work Idle",
        "Platform Health Check - Agent CPU Sleep Idle",
        "Platform Health Check - Agent Total Physical CPU Core Count"
    )
    $loopRows = New-Object System.Collections.Generic.List[object]
    foreach ($answer in $Answers) {
        if (-not $answer) { continue }
        if ($answer -match '^\s*Computer Name\s*,') { continue }
        $parts = @(SplitLoopAnswerFields $answer)
        if ($parts.Count -ne 14) { continue }
        $loopRows.Add([pscustomobject]@{
            "Computer Name" = $parts[0].Trim()
            "Platform Health Check - Maximum Cycle Minutes" = $parts[1].Trim()
            "Platform Health Check - Average Cycle Minutes" = $parts[2].Trim()
            "Platform Health Check - Last UDP Ping" = $parts[3].Trim()
            "Platform Health Check - Receiving UDP Pings" = $parts[4].Trim()
            "Platform Health Check - Command Polling Enabled" = $parts[5].Trim()
            "Platform Health Check - Command Polling Minutes" = $parts[6].Trim()
            "Platform Health Check - FastHashVerify Enabled" = $parts[7].Trim()
            "Platform Health Check - FastHashVerify Work ms" = $parts[8].Trim()
            "Platform Health Check - FastHashVerify Sleep ms" = $parts[9].Trim()
            "Platform Health Check - Agent Multicore Scaling Enabled" = $parts[10].Trim()
            "Platform Health Check - Agent CPU Work Idle" = $parts[11].Trim()
            "Platform Health Check - Agent CPU Sleep Idle" = $parts[12].Trim()
            "Platform Health Check - Agent Total Physical CPU Core Count" = $parts[13].Trim()
        })
    }
    if ($loopRows.Count) {
        $loopRows | Select-Object $columns | Export-Csv -LiteralPath $OutputPath -NoTypeInformation
        Log "Loop CSV written: $OutputPath ($($loopRows.Count) rows)"
    } else {
        ($columns -join ",") | Set-Content -LiteralPath $OutputPath -Encoding UTF8
        Log "Loop CSV written (header-only): $OutputPath"
    }
}

function IsUdpAnswer($Line) {
    $parts = @(SplitAnswerFields $Line 4)
    if ($parts.Count -lt 4) { return $false }
    return "$($parts[3])".Trim() -match '^(?i:true|false|yes|no|not reported|platform health check - receiving udp pings\b|receiving udp pings\b)'
}

function BuildUdpFromAnswers($Answers, $OutputPath) {
    $columns = @("Computer Name", "IPv4 Addresses", "Relay", "Platform Health Check - Receiving UDP Pings")
    $udpRows = New-Object System.Collections.Generic.List[object]
    foreach ($answer in $Answers) {
        if (-not $answer) { continue }
        if ($answer -match '^\s*Computer Name\s*,') { continue }
        $parts = @(SplitAnswerFields $answer 4)
        if ($parts.Count -lt 4) { continue }
        if (-not (IsUdpAnswer $answer)) { continue }
        $udpRows.Add([pscustomobject]@{
            "Computer Name" = $parts[0].Trim()
            "IPv4 Addresses" = $parts[1].Trim()
            "Relay" = $parts[2].Trim()
            "Platform Health Check - Receiving UDP Pings" = $parts[3].Trim()
        })
    }
    if ($udpRows.Count) {
        $udpRows | Select-Object $columns | Export-Csv -LiteralPath $OutputPath -NoTypeInformation
        Log "UDP notification CSV written: $OutputPath ($($udpRows.Count) rows)"
    } else {
        ($columns -join ",") | Set-Content -LiteralPath $OutputPath -Encoding UTF8
        Log "UDP CSV written (header-only): $OutputPath"
    }
}

# Build the relevance that returns the property descriptors of one analysis.
function AnalysisRelevance($Site, $AnalysisId) {
    '("Analysis Name=" & name of source analysis of it & " | Display Name=" & display name of it & " | Name=" & name of it & " | Source Name=" & source name of it & " | Source ID=" & (source id of it as string)) of bes properties whose (name of site of source analysis of it = "' + $Site + '" and id of source analysis of it = ' + $AnalysisId + ')'
}

# Action Site Evaluate Property rows use the REST property ID, not an analysis ID.
function GetActionSitePropertyNames {
    $url = $script:ApiQueryUrl -replace '/query$', '/properties'
    $attempt = 0
    while ($attempt -lt $QueryAttempts) {
        $attempt++
        try {
            $response = Invoke-WebRequest -Uri $url -Headers $script:Headers -UseBasicParsing -TimeoutSec $TimeoutSec
            [xml]$xml = $response.Content
            if ($null -eq $xml.BESAPI) { throw "Unexpected property-list response." }
            $names = @{}
            foreach ($property in @($xml.BESAPI.Property)) {
                $id = "$($property.ID)".Trim()
                $name = "$($property.Name)".Trim()
                if ($id -match '^\d+$' -and $name) { $names[$id] = $name }
            }
            return ,$names
        } catch {
            $detail = Err $_
            if ($attempt -ge $QueryAttempts) {
                throw "Action Site property list failed after $attempt attempt(s). Details: $detail"
            }
            Log "Action Site property list failed on attempt $attempt/$QueryAttempts. Retrying. Details: $detail" "WARN"
            Start-Sleep -Seconds $attempt
        }
    }
}

# Set up the API only when it is needed.
$script:ApiReady = $false
function EnsureApiReady($Purpose) {
    if ($script:ApiReady) { return }
    if ([string]::IsNullOrWhiteSpace($ApiQueryUrl)) { Fail "ApiQueryUrl is required for $Purpose" }
    if ([string]::IsNullOrWhiteSpace($BigFixUsername) -or [string]::IsNullOrWhiteSpace($BigFixPassword)) { Fail "BigFix credentials were not supplied." }
    $script:ApiQueryUrl = $ApiQueryUrl.Trim().TrimEnd("/")
    if ($script:ApiQueryUrl -notmatch "/api/query$") {
        if ($script:ApiQueryUrl -match "/api$") { $script:ApiQueryUrl += "/query" } else { $script:ApiQueryUrl += "/api/query" }
    }
    $auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes(("{0}:{1}" -f $BigFixUsername, $BigFixPassword)))
    $script:Headers = @{ Authorization = "Basic $auth"; Accept = "application/xml" }
    if ($IgnoreCertificateErrors) {
        if (-not ("BigFixTrustAll" -as [type])) {
            Add-Type "using System.Net; public static class BigFixTrustAll { public static void Enable() { ServicePointManager.ServerCertificateValidationCallback = delegate { return true; }; } }"
        }
        [BigFixTrustAll]::Enable()
        Log "Certificate validation bypass enabled." "WARN"
    }
    $script:ApiReady = $true
}

# Keep the original response body. Fail queries instead of saving incomplete captures.
function InvokeBigFixQueryRaw($Relevance, $Purpose = "BigFix API query") {
    $url = $script:ApiQueryUrl + "?relevance=" + [Uri]::EscapeDataString($Relevance)
    $attempt = 0
    while ($attempt -lt $QueryAttempts) {
        $attempt++
        try {
            $response = Invoke-WebRequest -Uri $url -Headers $script:Headers -UseBasicParsing -TimeoutSec $TimeoutSec
            $content = $response.Content
            [xml]$xml = $content
            $queryError = BigFixQueryErrorMessage $xml
            if ($queryError) {
                if (TestBigFixDatabaseCompatibilityError $queryError) {
                    StopForBigFixDatabaseCompatibility $Purpose $queryError
                }
                throw "BigFix query error: $queryError"
            }
            return [pscustomobject]@{
                Content = $content
                Count   = @($xml.BESAPI.Query.Result.Answer | Where-Object { $null -ne $_ }).Count
            }
        } catch {
            $detail = Err $_
            if ($attempt -ge $QueryAttempts) {
                throw "$Purpose failed after $attempt attempt(s). Details: $detail"
            }
            Log "$Purpose failed on attempt $attempt/$QueryAttempts. Retrying. Details: $detail" "WARN"
            Start-Sleep -Seconds $attempt
        }
    }
}

function ComputerSetRelevance($Filter) {
    $hasFilter  = -not [string]::IsNullOrWhiteSpace($Filter)
    $hasGroup   = -not [string]::IsNullOrWhiteSpace($ComputerGroup)
    $hasGroupId = -not [string]::IsNullOrWhiteSpace($ComputerGroupId)
    if (-not $hasFilter -and -not $hasGroup -and -not $hasGroupId) { return "set of BES computers" }
    if (($hasGroup -or $hasGroupId) -and $hasFilter) {
        # ComputerFilter is currently unused in production (always blank). Combined scope is not supported yet.
        throw "ComputerGroup/ComputerGroupId and ComputerFilter together are not supported."
    }
    if ($hasGroupId) {
        # Prefer the ID over the name: BigFix group names can be duplicated, but IDs are unique.
        return "set of members of bes computer groups whose (id of it = $ComputerGroupId)"
    }
    if ($hasGroup) {
        # BigFix relevance string literals escape an embedded double quote as a doubled quote.
        $esc = $ComputerGroup -replace '"', '""'
        return "set of members of bes computer groups whose (name of it as lowercase = `"$esc`" as lowercase)"
    }
    "set of BES computers whose ($Filter)"
}

function GroupMembershipRelevance {
    # The plural of members matching the selected group. Used by the scope probe
    # and by the capture check. Returns $null when no group is selected.
    if (-not [string]::IsNullOrWhiteSpace($ComputerGroupId)) {
        return "members of bes computer groups whose (id of it = $ComputerGroupId)"
    }
    if (-not [string]::IsNullOrWhiteSpace($ComputerGroup)) {
        $esc = $ComputerGroup -replace '"', '""'
        return "members of bes computer groups whose (name of it as lowercase = `"$esc`" as lowercase)"
    }
    $null
}

function ResolveScopeJsonPath {
    if (-not [string]::IsNullOrWhiteSpace($ScopeJson)) { return $ScopeJson }
    $base = $CaptureLoopXml
    if ([string]::IsNullOrWhiteSpace($base)) { $base = $OutputLoopCsv }
    if ([string]::IsNullOrWhiteSpace($base)) { $base = $CaptureTop10Xml }
    if ([string]::IsNullOrWhiteSpace($base)) { return $null }
    $dir = Split-Path -Parent $base
    if ([string]::IsNullOrWhiteSpace($dir)) { $dir = "." }
    Join-Path $dir "collection-scope.json"
}

function WriteScopeJson($Payload, $Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { return }
    try {
        $dir = Split-Path -Parent $Path
        if (-not [string]::IsNullOrWhiteSpace($dir) -and -not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        $json = $Payload | ConvertTo-Json -Depth 3
        # Overwrite in place. A later run rewrites this, so it always matches the capture.
        Set-Content -LiteralPath $Path -Value $json -Encoding UTF8
    } catch {
        Log "Could not write scope sidecar $Path. $(Err $_)" "WARN"
    }
}

function LogCollectionScope {
    # One scope line plus a JSON sidecar. The get_loop_health reader parses the
    # JSON sidecar first and falls back to the log line. Keep both stable.
    $total = "unknown"
    try { $total = @(InvokeBigFixQuery "number of bes computers")[0] } catch { }
    $groupRel = GroupMembershipRelevance
    $inScope = $total
    $resolvedName = $ComputerGroup
    $resolvedId = $ComputerGroupId
    $duplicateNameCount = 0
    if ($null -ne $groupRel) {
        try { $inScope = @(InvokeBigFixQuery "number of $groupRel")[0] } catch { $inScope = "unknown" }
        if (-not [string]::IsNullOrWhiteSpace($ComputerGroup) -and [string]::IsNullOrWhiteSpace($ComputerGroupId)) {
            try {
                $esc = $ComputerGroup -replace '"', '""'
                $matchRel = "bes computer groups whose (name of it as lowercase = `"$esc`" as lowercase)"
                $duplicateNameCount = [int](@(InvokeBigFixQuery "number of $matchRel")[0])
                if ($duplicateNameCount -gt 1) {
                    Log "Found $duplicateNameCount computer groups named '$ComputerGroup'. Pass ComputerGroupId to disambiguate." "WARN"
                }
                if ($duplicateNameCount -ge 1) {
                    $firstId = @(InvokeBigFixQuery "(id of it as string) of $matchRel")[0]
                    if (-not [string]::IsNullOrWhiteSpace($firstId)) { $resolvedId = $firstId }
                    $firstName = @(InvokeBigFixQuery "(name of it) of $matchRel")[0]
                    if (-not [string]::IsNullOrWhiteSpace($firstName)) { $resolvedName = $firstName }
                }
            } catch { }
        }
    }
    $scopedByLabel = "deployment"
    if (-not [string]::IsNullOrWhiteSpace($resolvedId)) {
        $scopedByLabel = "group_id"
    } elseif (-not [string]::IsNullOrWhiteSpace($resolvedName)) {
        $scopedByLabel = "group_name"
    }
    Log "Scope: group=""$resolvedName""; group_id=""$resolvedId""; in_scope=$inScope; total=$total; scoped_by=$scopedByLabel"
    $payload = [ordered]@{
        group         = $resolvedName
        group_id      = $resolvedId
        in_scope      = "$inScope"
        total         = "$total"
        scoped_by     = $scopedByLabel
        duplicate_name_count = $duplicateNameCount
        captured_at   = (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')
        loop_file     = $CaptureLoopXml
        udp_file      = $CaptureUdpXml
        top10_file    = $CaptureTop10Xml
    }
    $path = ResolveScopeJsonPath
    WriteScopeJson $payload $path
}

# Build batches from reported computer IDs.
function GetComputerIdBatches($Filter, $Size) {
    $setRel = ComputerSetRelevance $Filter
    $idRel = "(id of it as string) of elements of $setRel"
    $ids = @(InvokeBigFixQuery $idRel | ForEach-Object { [int64]$_ } | Sort-Object)
    if (-not $ids.Count) { return @() }
    Log "Computers in scope: $($ids.Count)"
    $batches = New-Object System.Collections.Generic.List[object]
    for ($i = 0; $i -lt $ids.Count; $i += $Size) {
        $last = [Math]::Min($i + $Size, $ids.Count) - 1
        $batchIds = @($ids[$i..$last])
        $batches.Add([pscustomobject]@{
            Low      = $ids[$i]
            High     = $ids[$last]
            Expected = $last - $i + 1
            Ids      = $batchIds
        })
    }
    $batches
}

function NewComputerIdBatch($Ids) {
    $items = @($Ids)
    [pscustomobject]@{
        Low      = $items[0]
        High     = $items[$items.Count - 1]
        Expected = $items.Count
        Ids      = $items
    }
}

# Retry a failed or short batch as smaller batches.
function CaptureBatchWithFallback($Template, $OutputPath, $Label, $Filter, $Batch, $BatchName, [bool]$RequireFullCount) {
    # Intersect the scoped set with the batch ID range. Earlier code built
    # "set of BES computers whose (id range)" which captured every computer in
    # that range, ignoring the group or filter test from ComputerSetRelevance.
    # Using elements of that set keeps the group membership in play, so a batch
    # whose min and max span nonmembers still excludes them.
    $setRel = ComputerSetRelevance $Filter
    $scope = "id of it >= $($Batch.Low) and id of it <= $($Batch.High)"
    $rel = $Template.Replace("COMPUTERSET", "set of ((elements of ($setRel)) whose ($scope))")
    try {
        $result = InvokeBigFixQueryRaw $rel "$Label batch $BatchName"
        if ($result.Count -gt $Batch.Expected) {
            # An answer count above the scoped membership means outsiders were
            # returned. The scoped relevance should have excluded them.
            throw "Excess response: $($result.Count) answers for $($Batch.Expected) scoped computers."
        }
        if ($RequireFullCount -and $result.Count -lt $Batch.Expected) {
            throw "Short response: $($result.Count) answers for $($Batch.Expected) computers."
        }
        Add-Content -LiteralPath $OutputPath -Value $result.Content -Encoding UTF8
        Log "$Label batch $($BatchName): ids $($Batch.Low)-$($Batch.High), $($result.Count) answers"
        return [int]$result.Count
    } catch {
        $detail = Err $_
        if ($Batch.Expected -le 1) {
            throw "$Label batch $BatchName failed for computer id $($Batch.Low). Details: $detail"
        }
        $split = [int][Math]::Floor($Batch.Ids.Count / 2)
        $leftIds = @($Batch.Ids[0..($split - 1)])
        $rightIds = @($Batch.Ids[$split..($Batch.Ids.Count - 1)])
        Log "$Label batch $BatchName failed for ids $($Batch.Low)-$($Batch.High). Retrying as two smaller batches. Details: $detail" "WARN"
        $left = NewComputerIdBatch $leftIds
        $right = NewComputerIdBatch $rightIds
        $leftCount = CaptureBatchWithFallback $Template $OutputPath $Label $Filter $left "$BatchName.a" $RequireFullCount
        $rightCount = CaptureBatchWithFallback $Template $OutputPath $Label $Filter $right "$BatchName.b" $RequireFullCount
        return [int]$leftCount + [int]$rightCount
    }
}

# Run the template for each batch and append the response to the capture.
# COMPUTERSET is replaced with that batch's computers.
function CaptureBatched($Template, $OutputPath, $Label, $Filter, $Size) {
    EnsureApiReady "capturing $Label"
    $batches = @(GetComputerIdBatches $Filter $Size)
    if (-not $batches.Count) { Fail "No computers in scope for $Label. Check the ComputerFilter." }
    Remove-Item -LiteralPath $OutputPath -ErrorAction SilentlyContinue
    $expected = ($batches | Measure-Object -Property Expected -Sum).Sum
    $captured = 0
    $index = 0
    foreach ($b in $batches) {
        $index++
        $captured += CaptureBatchWithFallback $Template $OutputPath $Label $Filter $b "$index/$($batches.Count)" $true
    }
    # Reject short captures.
    if ($captured -lt $expected) {
        Fail "$Label capture is short: $captured answers for $expected computers. Lower -BatchSize and run again."
    }
    Log "$Label capture complete: $captured answers for $expected computers -> $OutputPath"
    $captured
}

function InvokeBigFixQuery($Relevance) {
    $url = $ApiQueryUrl + "?relevance=" + [Uri]::EscapeDataString($Relevance)
    Log "Request URL: $url"
    $response = InvokeBigFixQueryRaw $Relevance "BigFix API query"
    [xml]$xml = $response.Content
    # Ignore null answers so an empty result does not create a blank row.
    @($xml.BESAPI.Query.Result.Answer | Where-Object { $null -ne $_ } | ForEach-Object { $_.InnerText })
}

# --- Main ------------------------------------------------------------------

try {
    "BigFix single-input query started: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" | Set-Content -LiteralPath $LogFile -Encoding UTF8
} catch {
    if (-not $Quiet) { Write-Host "ERROR: Cannot write log file: $LogFile" }
    exit 1
}
if ($QueryAttempts -lt 1) { $QueryAttempts = 1 }

# --- Capture ---------------------------------------------------------------
# Use the existing loop relevance with COMPUTERSET replaced per batch.
# The CSV parser splits fields on commas. Keep duplicate-property diagnostics comma-free.
$LoopTemplate = @'
(item 0 of it & "," & item 1 of it & "," & item 2 of it & "," & item 3 of it & "," & item 4 of it & "," & item 5 of it & "," & item 6 of it & "," & item 7 of it & "," & item 8 of it & "," & item 9 of it & "," & item 10 of it & "," & item 11 of it & "," & item 12 of it & "," & item 13 of it)
of (item 0 of it, item 1 of it, item 2 of it, item 3 of it, item 4 of it, item 5 of it, item 6 of it, item 7 of it, item 8 of it, item 9 of it, item 10 of it, item 11 of it, item 12 of it, item 13 of it)
of
(
  (
    (if exists name of item 0 of it then name of item 0 of it else "Computer ID " & (id of item 0 of it as string)),
    (if (size of item 1 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 1 of it)) else (if (size of item 1 of it > 1) then (("Platform Health Check - Maximum Cycle Minutes Duplicates: " & (size of item 1 of it as string) & " matching properties") as string) else ("Platform Health Check - Maximum Cycle Minutes Property Does Not Exist"))),
    (if (size of item 2 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 2 of it)) else (if (size of item 2 of it > 1) then (("Platform Health Check - Average Cycle Minutes Duplicates: " & (size of item 2 of it as string) & " matching properties") as string) else ("Platform Health Check - Average Cycle Minutes Property Does Not Exist"))),
    (if (size of item 3 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 3 of it)) else (if (size of item 3 of it > 1) then (("Platform Health Check - Last UDP Ping Duplicates: " & (size of item 3 of it as string) & " matching properties") as string) else ("Platform Health Check - Last UDP Ping Property Does Not Exist"))),
    (if (size of item 4 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 4 of it)) else (if (size of item 4 of it > 1) then (("Platform Health Check - Receiving UDP Pings Duplicates: " & (size of item 4 of it as string) & " matching properties") as string) else ("Platform Health Check - Receiving UDP Pings Property Does Not Exist"))),
    (if (size of item 5 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 5 of it)) else (if (size of item 5 of it > 1) then (("Platform Health Check - Command Polling Enabled Duplicates: " & (size of item 5 of it as string) & " matching properties") as string) else ("Platform Health Check - Command Polling Enabled Property Does Not Exist"))),
    (if (size of item 6 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 6 of it)) else (if (size of item 6 of it > 1) then (("Platform Health Check - Command Polling Minutes Duplicates: " & (size of item 6 of it as string) & " matching properties") as string) else ("Platform Health Check - Command Polling Minutes Property Does Not Exist"))),
    (if (size of item 7 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 7 of it)) else (if (size of item 7 of it > 1) then (("Platform Health Check - FastHashVerify Enabled Duplicates: " & (size of item 7 of it as string) & " matching properties") as string) else ("Platform Health Check - FastHashVerify Enabled Property Does Not Exist"))),
    (if (size of item 8 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 8 of it)) else (if (size of item 8 of it > 1) then (("Platform Health Check - FastHashVerify Work ms Duplicates: " & (size of item 8 of it as string) & " matching properties") as string) else ("Platform Health Check - FastHashVerify Work ms Property Does Not Exist"))),
    (if (size of item 9 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 9 of it)) else (if (size of item 9 of it > 1) then (("Platform Health Check - FastHashVerify Sleep ms Duplicates: " & (size of item 9 of it as string) & " matching properties") as string) else ("Platform Health Check - FastHashVerify Sleep ms Property Does Not Exist"))),
    (if (size of item 10 of it = 1) then ((if it = "" then "Not Applicable" else it) of concatenation ";" of values of results (item 0 of it, elements of item 10 of it)) else (if (size of item 10 of it > 1) then (("Platform Health Check - Agent Multicore Scaling Enabled Duplicates: " & (size of item 10 of it as string) & " matching properties") as string) else ("Platform Health Check - Agent Multicore Scaling Enabled Property Does Not Exist"))),
    (if (size of item 11 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 11 of it)) else (if (size of item 11 of it > 1) then (("Platform Health Check - Agent CPU Work Idle Duplicates: " & (size of item 11 of it as string) & " matching properties") as string) else ("Platform Health Check - Agent CPU Work Idle Property Does Not Exist"))),
    (if (size of item 12 of it = 1) then ((if it = "" then "Not Set" else it) of concatenation ";" of values of results (item 0 of it, elements of item 12 of it)) else (if (size of item 12 of it > 1) then (("Platform Health Check - Agent CPU Sleep Idle Duplicates: " & (size of item 12 of it as string) & " matching properties") as string) else ("Platform Health Check - Agent CPU Sleep Idle Property Does Not Exist"))),
    (if (size of item 13 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 13 of it)) else (if (size of item 13 of it > 1) then (("Platform Health Check - Agent Total Physical CPU Core Count Duplicates: " & (size of item 13 of it as string) & " matching properties") as string) else ("Platform Health Check - Agent Total Physical CPU Core Count Property Does Not Exist")))
  )
  of (elements of item 0 of it, item 1 of it, item 2 of it, item 3 of it, item 4 of it, item 5 of it, item 6 of it, item 7 of it, item 8 of it, item 9 of it, item 10 of it, item 11 of it, item 12 of it, item 13 of it)
)
of
(
  COMPUTERSET,
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Maximum Cycle Minutes") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Average Cycle Minutes") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Last UDP Ping") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Receiving UDP Pings") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Command Polling Enabled") as lowercase or name of it as lowercase = ("Platform Health Check - Command Polling Enbaled") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Command Polling Minutes") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - FastHashVerify Enabled") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - FastHashVerify Work ms") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - FastHashVerify Sleep ms") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Agent Multicore Scaling Enabled") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Agent CPU Work Idle") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Agent CPU Sleep Idle") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"),
  set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Agent Total Physical CPU Core Count") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)")
)
'@
$LoopTemplate = ($LoopTemplate -replace '\s+', ' ').Trim()

$UdpTemplate = '(item 0 of it & ", " & item 1 of it & ", " & item 2 of it & ", " & item 3 of it) of (item 0 of it, item 1 of it, item 2 of it, item 3 of it) of (((if exists name of item 0 of it then name of item 0 of it else "Computer ID " & (id of item 0 of it as string)),(if (size of item 1 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 1 of it)) else (if (size of item 1 of it > 1) then (("IP Address Duplicates: " & (size of item 1 of it as string) & " matching properties") as string) else ("IP Address Property Does Not Exist"))),(if (size of item 2 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 2 of it)) else (if (size of item 2 of it > 1) then (("Relay Duplicates: " & (size of item 2 of it as string) & " matching properties") as string) else ("Relay Property Does Not Exist"))),(if (size of item 3 of it = 1) then ((if it = "" then "Not Reported" else it) of concatenation ";" of values of results (item 0 of it, elements of item 3 of it)) else (if (size of item 3 of it > 1) then (("Platform Health Check - Receiving UDP Pings Duplicates: " & (size of item 3 of it as string) & " matching properties") as string) else ("Platform Health Check - Receiving UDP Pings Property Does Not Exist")))) of (elements of item 0 of it, item 1 of it, item 2 of it, item 3 of it)) of (COMPUTERSET, set of bes properties whose (reserved flag of it AND name of it as lowercase = ("IP Address") as lowercase), set of bes properties whose (name of it as lowercase = ("Relay") as lowercase), set of bes properties whose ((name of it as lowercase = ("Platform Health Check - Receiving UDP Pings") as lowercase) and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"))'

# Scope the Top 10 query by computer so it can be batched and checked.
$Top10Template = 'values of results (elements of COMPUTERSET, elements of set of bes properties whose (name of it = "Platform Health Check - Top 10 Slow Evaluations" and name of source analysis of it = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"))'

# Use one active copy of the analysis, the one with the highest ID. Matching by name
# alone also picked up inactive copies and copies in other sites. Each property then
# matched twice and the loop rows held no values.
$ClientPerformanceAnalysis = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"
$AnalysisNameFilter = 'name of source analysis of it = "' + $ClientPerformanceAnalysis + '"'

function ResolveClientPerformanceAnalysis {
    EnsureApiReady "finding the Client Performance analysis"
    $rel = '(id of it as string & "|" & name of site of it) of bes fixlets whose (analysis flag of it and name of it = "' + $ClientPerformanceAnalysis + '" and exists best activation whose (active flag of it = true) of it)'
    $copies = @(InvokeBigFixQuery $rel | ForEach-Object {
        $fields = "$_".Split("|", 2)
        [pscustomobject]@{ Id = [int64]$fields[0]; Site = $fields[1] }
    } | Sort-Object -Property Id -Descending)
    if (-not $copies.Count) {
        Fail "No active copy of the $ClientPerformanceAnalysis analysis was found. Activate it, let Clients report, and run the collection again."
    }
    $chosen = $copies[0]
    if ($copies.Count -gt 1) {
        $found = ($copies | ForEach-Object { "$($_.Site) analysis $($_.Id)" }) -join "; "
        Log "Found $($copies.Count) active copies of $ClientPerformanceAnalysis ($found). Using the newest, $($chosen.Site) analysis $($chosen.Id)." "WARN"
    } else {
        Log "Using $($chosen.Site) analysis $($chosen.Id) for the Client Performance properties."
    }
    'name of site of source analysis of it = "' + $chosen.Site.Replace('"', '%22') + '" and id of source analysis of it = ' + $chosen.Id
}

# Resolve one source for the whole capture so loop, UDP, and Top 10 use the same analysis.
$capturing = @($CaptureLoopXml, $CaptureUdpXml, $CaptureTop10Xml | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
if ($capturing.Count) {
    $analysisFilter = ResolveClientPerformanceAnalysis
    $LoopTemplate = $LoopTemplate.Replace($AnalysisNameFilter, $analysisFilter)
    $UdpTemplate = $UdpTemplate.Replace($AnalysisNameFilter, $analysisFilter)
    $Top10Template = $Top10Template.Replace($AnalysisNameFilter, $analysisFilter)
    LogCollectionScope
}

if (-not [string]::IsNullOrWhiteSpace($CaptureLoopXml)) {
    [void](CaptureBatched $LoopTemplate $CaptureLoopXml "Loop times" $ComputerFilter $BatchSize)
    $LoopXml = $CaptureLoopXml
}
if (-not [string]::IsNullOrWhiteSpace($CaptureUdpXml)) {
    [void](CaptureBatched $UdpTemplate $CaptureUdpXml "UDP notification" $ComputerFilter $BatchSize)
    $UdpXml = $CaptureUdpXml
}
if (-not [string]::IsNullOrWhiteSpace($CaptureTop10Xml)) {
    # This property is optional. Report a short answer count but do not fail.
    EnsureApiReady "capturing Top 10"
    $batches = @(GetComputerIdBatches $ComputerFilter $BatchSize)
    Remove-Item -LiteralPath $CaptureTop10Xml -ErrorAction SilentlyContinue
    $t10 = 0
    $n = 0
    foreach ($b in $batches) {
        $n++
        $t10 += CaptureBatchWithFallback $Top10Template $CaptureTop10Xml "Top 10" $ComputerFilter $b "$n/$($batches.Count)" $false
    }
    Log "Top 10 capture complete: $t10 answers from $($batches.Count) batches -> $CaptureTop10Xml"
    $Top10Input = $CaptureTop10Xml
}

if (-not (Test-Path -LiteralPath $LoopXml)) { Fail "Loop XML input is missing: $LoopXml" }
$top10Source = if ([string]::IsNullOrWhiteSpace($Top10Input)) { $LoopXml } else { $Top10Input }

# Loop CSV.
if (-not [string]::IsNullOrWhiteSpace($OutputLoopCsv)) {
    $loopAnswers = ReadAnswers $LoopXml
    Log "Collected $($loopAnswers.Count) loop answers from $LoopXml"
    BuildLoopFromAnswers $loopAnswers $OutputLoopCsv
}

# UDP CSV.
if ([string]::IsNullOrWhiteSpace($UdpXml)) {
    Log "UDP XML input omitted; writing header-only UDP CSV" "WARN"
    BuildUdpFromAnswers @() $OutputUdpCsv
} else {
    $udpAnswers = ReadAnswers $UdpXml
    Log "Collected $($udpAnswers.Count) UDP notification answers from $UdpXml"
    BuildUdpFromAnswers $udpAnswers $OutputUdpCsv
}

# Summarize each Top 10 lookup while reading the rows.
$agg = New-Object 'System.Collections.Generic.Dictionary[string,object]'
$rowsSeen = 0
foreach ($answer in (ReadAnswers $top10Source)) {
    $m = $Top10LineRegex.Match("$answer".Trim().Trim([char]0xFEFF).Trim('"'))
    if (-not $m.Success) { continue }
    $rowsSeen++
    $lookup = $m.Groups['lookup'].Value.Trim()
    $sec = 0.0
    [void][double]::TryParse($m.Groups['sec'].Value, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$sec)
    $stats = $null
    if ($agg.TryGetValue($lookup, [ref]$stats)) {
        $stats[0]++
        $stats[1] += $sec
        if ($sec -gt $stats[2]) { $stats[2] = $sec }
    } else {
        $agg[$lookup] = [double[]]@(1, $sec, $sec)
    }
}
Log "Aggregated $rowsSeen top10 rows into $($agg.Count) distinct lookups from $top10Source"

$topColumns = @("Occurrences", "AvgClientProcessingSeconds", "TotalClientProcessingSeconds", "MaxClientProcessingSeconds", "Status", "Result")
if ($agg.Count -eq 0) {
    Log "No Top10 rows found in input; writing header-only Top10 CSV"
    ($topColumns -join ",") | Set-Content -LiteralPath $OutputTop10Csv -Encoding UTF8
    exit 0
}
if ($TopCount -le 0) { $TopCount = 10 }

# Classify each lookup. Background rows resolve locally.
$candidates = New-Object System.Collections.Generic.List[object]
foreach ($entry in $agg.GetEnumerator()) {
    $stats = $entry.Value
    $c = [pscustomobject]@{
        Lookup = $entry.Key; Site = ""; AnalysisId = 0; Property = ""
        NeedsLookup = $false; IsActionSiteProperty = $false; Status = "OK"; Result = ""
        Occurrences = [int]$stats[0]
        AvgClientProcessingSeconds = $stats[1] / $stats[0]
        TotalClientProcessingSeconds = $stats[1]
        MaxClientProcessingSeconds = $stats[2]
    }
    $m = $LookupRegex.Match($entry.Key)
    if (-not $m.Success) {
        $c.Status = "PARSE FAILED"
        $c.Result = "Expected lookup format: Site Name.AnalysisId:Property Name"
    } else {
        $c.Site = $m.Groups['site'].Value.Trim()
        $c.AnalysisId = [int]$m.Groups['analysisId'].Value
        $c.Property = $m.Groups['property'].Value.Trim()
        if ($c.Property -eq "Background Evaluation") {
            if ($c.Site -match '^CustomSite_(.+)$') { $c.Result = "Background Evaluation of Custom Site: $($matches[1])" }
            else { $c.Result = "Background Evaluation of External Site: $($c.Site)" }
        } else {
            $c.NeedsLookup = $true
            $c.IsActionSiteProperty = $c.Site -ieq "actionsite" -and $c.Property -match '^Evaluate Property \d+$'
        }
    }
    $candidates.Add($c)
}
Log "Prepared candidate groups: $($candidates.Count)"

if (@($candidates | Where-Object { $_.NeedsLookup }).Count -gt 0) {
    EnsureApiReady "resolving Top10 lookups"
}

$actionSitePropertyNames = @{}
$actionSitePropertyError = ""
if (@($candidates | Where-Object { $_.IsActionSiteProperty }).Count -gt 0) {
    try {
        $actionSitePropertyNames = GetActionSitePropertyNames
        Log "Fetched $($actionSitePropertyNames.Count) Action Site property names"
    } catch {
        $actionSitePropertyError = Err $_
        Log $actionSitePropertyError "WARN"
    }
}

# Query each analysis once and index its property descriptors.
$analysisIndex = New-Object 'System.Collections.Generic.Dictionary[string,object]'
$analysisError = New-Object 'System.Collections.Generic.Dictionary[string,string]'
foreach ($c in $candidates) {
    if (-not $c.NeedsLookup) { continue }
    if ($c.IsActionSiteProperty -and $actionSitePropertyNames.ContainsKey("$($c.AnalysisId)")) { continue }
    # The key is the analysis ID, a pipe, then the site name. The first pipe ends the numeric ID.
    $key = "$($c.AnalysisId)|$($c.Site)"
    if ($analysisIndex.ContainsKey($key) -or $analysisError.ContainsKey($key)) { continue }
    try {
        $rows = @(InvokeBigFixQuery (AnalysisRelevance $c.Site $c.AnalysisId))
        $index = New-Object 'System.Collections.Generic.Dictionary[string,object]'
        foreach ($row in $rows) {
            $d = $DescriptorRegex.Match("$row")
            if (-not $d.Success) { Log "Descriptor did not parse: $row" "WARN"; continue }
            $keys = @(("D|" + $d.Groups['dn'].Value), ("N|" + $d.Groups['n'].Value), ("S|" + $d.Groups['sn'].Value))
            $sid = [int64]0
            if ([int64]::TryParse($d.Groups['sid'].Value.Trim(), [ref]$sid)) { $keys += ("I|" + $sid) }
            foreach ($k in $keys) {
                if (-not $index.ContainsKey($k)) { $index[$k] = New-Object System.Collections.Generic.List[string] }
                $index[$k].Add("$row")
            }
        }
        $analysisIndex[$key] = $index
        Log "Fetched $($rows.Count) property descriptors for $($c.Site) analysis $($c.AnalysisId)"
    } catch {
        $analysisError[$key] = Err $_
        Log "Analysis query failed for $($c.Site) analysis $($c.AnalysisId): $($analysisError[$key])" "WARN"
    }
}

# Match lookups by display name, property name, source name, or source ID.
foreach ($c in $candidates) {
    if (-not $c.NeedsLookup) { continue }
    if ($c.IsActionSiteProperty -and $actionSitePropertyNames.ContainsKey("$($c.AnalysisId)")) {
        $name = $actionSitePropertyNames["$($c.AnalysisId)"]
        $c.Status = "OK"
        $c.Result = "Retrieved Property: $name ($($c.Lookup))"
        continue
    }
    $key = "$($c.AnalysisId)|$($c.Site)"
    if ($analysisError.ContainsKey($key)) {
        $c.Status = "ERROR"
        $c.Result = $analysisError[$key]
        continue
    }
    $index = $analysisIndex[$key]
    $keys = @(("D|" + $c.Property), ("N|" + $c.Property), ("S|" + $c.Property))
    $sid = [int64]0
    if ($c.Property -match '(\d+)$' -and [int64]::TryParse($matches[1], [ref]$sid)) { $keys += ("I|" + $sid) }
    $seenRows = New-Object 'System.Collections.Generic.HashSet[string]'
    $answers = New-Object System.Collections.Generic.List[string]
    foreach ($k in $keys) {
        $bucket = $null
        if ($index.TryGetValue($k, [ref]$bucket)) {
            foreach ($row in $bucket) { if ($seenRows.Add($row)) { $answers.Add($row) } }
        }
    }
    if ($answers.Count) { $c.Status = "OK"; $c.Result = ($answers -join " ; ") }
    elseif ($c.IsActionSiteProperty -and $actionSitePropertyError) {
        $c.Status = "ERROR"
        $c.Result = "$($c.Lookup) | $actionSitePropertyError"
    } else { $c.Status = "NO RESULTS"; $c.Result = $c.Lookup }
}

# Combine rows that resolve to the same name.
$groups = New-Object 'System.Collections.Generic.Dictionary[string,object]'
foreach ($c in $candidates) {
    $g = $null
    if (-not $groups.TryGetValue($c.Result, [ref]$g)) {
        $g = @{ Occurrences = 0; Total = 0.0; Max = 0.0; Statuses = New-Object 'System.Collections.Generic.HashSet[string]' }
        $groups[$c.Result] = $g
    }
    $g.Occurrences += $c.Occurrences
    $g.Total += $c.TotalClientProcessingSeconds
    if ($c.MaxClientProcessingSeconds -gt $g.Max) { $g.Max = $c.MaxClientProcessingSeconds }
    [void]$g.Statuses.Add($c.Status)
}

$report = New-Object System.Collections.Generic.List[object]
foreach ($entry in $groups.GetEnumerator()) {
    $g = $entry.Value
    $report.Add([pscustomobject]@{
        Occurrences = [int]$g.Occurrences
        AvgClientProcessingSeconds = [math]::Round($g.Total / $g.Occurrences, 3)
        TotalClientProcessingSeconds = [math]::Round($g.Total, 3)
        MaxClientProcessingSeconds = [math]::Round($g.Max, 3)
        Status = (@($g.Statuses | Sort-Object) -join " ; ")
        Result = $entry.Key
        SortSeconds = $g.Total / $g.Occurrences
    })
}

# Sort by average time, then total time, count, and name.
$report = @($report | Sort-Object @{e={$_.SortSeconds};d=$true}, @{e={$_.TotalClientProcessingSeconds};d=$true}, @{e={$_.Occurrences};d=$true}, Result | Select-Object -First $TopCount)
if ($report.Count) {
    $report | Select-Object $topColumns | Export-Csv -LiteralPath $OutputTop10Csv -NoTypeInformation
} else {
    ($topColumns -join ",") | Set-Content -LiteralPath $OutputTop10Csv -Encoding UTF8
}

$ok = @($candidates | Where-Object { $_.Status -eq "OK" }).Count
$none = @($candidates | Where-Object { $_.Status -eq "NO RESULTS" }).Count
$err = @($candidates | Where-Object { $_.Status -eq "ERROR" }).Count
$parse = @($candidates | Where-Object { $_.Status -eq "PARSE FAILED" }).Count
Log "Query run finished. OK=$ok; No Results=$none; Errors=$err; Parse Failed=$parse"
Log "Top10 Result CSV: $OutputTop10Csv"

# Exit 108 when a lookup fails or cannot be parsed. Rows with no results do not change the exit code. The CSV is still written.
if ($err -gt 0 -or $parse -gt 0) { exit 108 }
exit 0
