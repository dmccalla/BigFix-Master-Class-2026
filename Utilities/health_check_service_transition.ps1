# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][ValidateSet('Stopped', 'Running')][string]$Target,
    [string]$LogPath
)

# BEGIN INLINE SERVICE CONTROL
# This body is embedded in the BES tasks by service_transition_commands.py.
# Pending is a Windows service state, not evidence that an elapsed limit failed.
#
# Limits approved on 12-21-2026 as proposed Health Check policy.
# They are not measured values and not product documentation values. One
# limit covers the whole request. A retry, a recovery step or a state change
# never resets it.
# Exit codes for the Console:
#   24010  the service was not seen Stopped within the limit
#   24011  the service was not seen Running and stable within the limit
#   24012  Windows returned an error, or the service was not found
# Each failure is logged with the elapsed time, the last observed state and
# when it was seen. The task never kills a service process.
$ErrorActionPreference = 'Stop';
$script:HCMaxSeconds = 3600;
$script:HCExitCode = 0;
$script:HCReached = $false;
$script:HCStateSeen = 'unknown';
$script:HCSeenAt = 'never';
$script:HCStartRequestedAt = -1;
$script:HCStartRetried = $false;
$script:HCClock = [Diagnostics.Stopwatch]::StartNew();
if (-not $LogPath) {
    $LogPath = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'MasterClassWorkbench\ServiceTransitions.log';
};
function Write-HCServiceStatus([string]$Message) {
    $entry = [DateTime]::UtcNow.ToString('o') + ' [' + $Name + '] ' + $Message;
    Write-Output $entry;
    try {
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($LogPath));
        [IO.File]::AppendAllText($LogPath, $entry + [Environment]::NewLine);
    } catch {
        Write-Warning ('Cannot write service status log: ' + $_.Exception.Message);
    };
};
function Get-HCElapsed {
    return [Math]::Floor($script:HCClock.Elapsed.TotalSeconds);
};
function Get-HCServiceProcessId($Controller) {
    # The process ID shows whether the service restarted during the stability
    # check. A lookup failure returns 0, so the check then relies on the state.
    try {
        return [int](Get-CimInstance -ClassName Win32_Service -Filter ('Name=''' + $Controller.ServiceName + '''')).ProcessId;
    } catch {
        return 0;
    };
};
function Request-HCStart($Controller) {
    $script:HCStartRequestedAt = $script:HCClock.Elapsed.TotalSeconds;
    $Controller.Start();
};
function Wait-HCServiceState($Controller, [string]$DesiredState) {
    # Sets HCReached. Returns when the state is reached or the limit passes.
    $script:HCReached = $false;
    $stableSince = -1;
    $stableId = 0;
    $nextLog = 0;
    while ($true) {
        $Controller.Refresh();
        $state = $Controller.Status.ToString();
        $elapsed = $script:HCClock.Elapsed.TotalSeconds;
        $script:HCStateSeen = $state;
        $script:HCSeenAt = [DateTime]::UtcNow.ToString('o');
        if ($state -eq $DesiredState) {
            if ($DesiredState -eq 'Stopped') {
                Write-HCServiceStatus ('Stopped after ' + (Get-HCElapsed) + ' seconds');
                $script:HCReached = $true;
                return;
            };
            # Running counts once the same process has stayed Running for 10
            # seconds. That shows brief stability, not application readiness.
            $processId = Get-HCServiceProcessId $Controller;
            if ($stableSince -lt 0 -or $processId -ne $stableId) {
                $stableSince = $elapsed;
                $stableId = $processId;
            } elseif (($elapsed - $stableSince) -ge 10) {
                Write-HCServiceStatus ('Running after ' + (Get-HCElapsed) + ' seconds; same process for 10 seconds; process=' + $processId);
                $script:HCReached = $true;
                return;
            };
        } else {
            $stableSince = -1;
            # A start request that leaves the service Stopped for 30 seconds
            # is made once more. The limit still runs from the first request.
            if ($DesiredState -eq 'Running' -and $state -eq 'Stopped' -and $script:HCStartRequestedAt -ge 0 -and -not $script:HCStartRetried -and ($elapsed - $script:HCStartRequestedAt) -ge 30) {
                Write-HCServiceStatus 'Still Stopped 30 seconds after the start request. Requesting the start once more';
                $script:HCStartRetried = $true;
                Request-HCStart $Controller;
            };
        };
        if ($elapsed -ge $script:HCMaxSeconds) {
            Write-HCServiceStatus ('Limit of ' + $script:HCMaxSeconds + ' seconds reached waiting for ' + $DesiredState + '; last state=' + $state);
            return;
        };
        if ($elapsed -ge $nextLog) {
            Write-HCServiceStatus ('Waiting for ' + $DesiredState + '; state=' + $state + '; elapsed=' + (Get-HCElapsed) + ' seconds');
            $nextLog = $elapsed + 30;
        };
        Start-Sleep -Seconds 1;
    };
};
$s = $null;
try {
    $s = (@(Get-Service -Name $Name -ErrorAction SilentlyContinue) + @(Get-Service -DisplayName $Name -ErrorAction SilentlyContinue))[0];
    if ($null -eq $s) { throw 'Service not found' };
    $s.Refresh();
    $script:HCStateSeen = $s.Status.ToString();
    $script:HCSeenAt = [DateTime]::UtcNow.ToString('o');
    Write-HCServiceStatus ('Requested ' + $Target + '; initial state=' + $s.Status + '; limit=' + $script:HCMaxSeconds + ' seconds');
    $script:HCReached = $true;
    if ($Target -eq 'Stopped') {
        if ($s.Status -eq 'StartPending') { Wait-HCServiceState $s 'Running' };
        if ($script:HCReached) {
            if ($s.Status -ne 'Stopped' -and $s.Status -ne 'StopPending') {
                Stop-Service -InputObject $s -Force -NoWait -ErrorAction Stop;
            };
            Wait-HCServiceState $s 'Stopped';
        };
        if (-not $script:HCReached) { $script:HCExitCode = 24010 };
    } else {
        if ($s.Status -eq 'StopPending') { Wait-HCServiceState $s 'Stopped' };
        if ($script:HCReached) {
            if ($s.Status -ne 'Running' -and $s.Status -ne 'StartPending') { Request-HCStart $s };
            Wait-HCServiceState $s 'Running';
        };
        if (-not $script:HCReached) { $script:HCExitCode = 24011 };
    };
} catch {
    $failure = $_.Exception.Message;
    Write-HCServiceStatus ('ERROR: ' + $failure);
    $script:HCExitCode = 24012;
    if ($null -ne $s) {
        # Recovery shares the same limit. It never waits past it.
        try {
            $s.Refresh();
            $script:HCReached = $true;
            if ($s.Status -eq 'StopPending') {
                Write-HCServiceStatus 'Recovery: waiting for the outstanding stop before restoring Running';
                Wait-HCServiceState $s 'Stopped';
            };
            if ($script:HCReached -and $s.Status -eq 'Stopped') {
                Write-HCServiceStatus 'Recovery: restoring Running after the failed operation';
                Request-HCStart $s;
                Wait-HCServiceState $s 'Running';
            } elseif ($script:HCReached -and $s.Status -eq 'StartPending') {
                Wait-HCServiceState $s 'Running';
            };
            $s.Refresh();
            $script:HCStateSeen = $s.Status.ToString();
            $script:HCSeenAt = [DateTime]::UtcNow.ToString('o');
            if ($s.Status -ne 'Running') { throw ('Service is ' + $s.Status + ', not Running') };
            Write-HCServiceStatus ('FAILED operation; final state=' + $s.Status);
        } catch {
            Write-HCServiceStatus ('RECOVERY FAILED: ' + $_.Exception.Message + '; last state=' + $s.Status + '; operator intervention required');
        };
    };
};
if ($script:HCExitCode -ne 0) {
    Write-HCServiceStatus ('FAILED with exit code ' + $script:HCExitCode + ' after ' + (Get-HCElapsed) + ' seconds; last state=' + $script:HCStateSeen + ' seen at ' + $script:HCSeenAt);
    if ($script:HCExitCode -eq 24010) {
        # The stop request stays with Windows, which accepts a start request
        # only for a stopped service. The task cannot wait past its limit, so
        # it leaves the service to the operator and the log says so.
        Write-HCServiceStatus 'The stop request is still outstanding. The service may stop later. This task will not start it again';
    };
};
exit $script:HCExitCode;
