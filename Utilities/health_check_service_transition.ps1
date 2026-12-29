# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][ValidateSet('Stopped', 'Running')][string]$Target,
    [string]$HCServiceLabel = 'Service',
    [string]$HCModule = 'Health Check logging',
    [string]$HCHadr = '0',
    [string]$HCStopFlag = '0',
    [string]$LogPath
)

# BEGIN INLINE SERVICE CONTROL
# This body is embedded in the BES tasks by service_transition_commands.py,
# after the cluster functions in health_check_cluster_guard.ps1. It uses
# Write-HCServiceStatus, Resolve-HCService, Get-HCOwnership and
# Get-HCRunningDependents from there.
# Pending is a Windows service state, not evidence that an elapsed limit failed.
#
# These limits are local Health Check policy.
# They are not measured values and not product documentation values. One
# limit covers the whole request. A retry, a recovery step or a state change
# never resets it.
# Exit codes for the Console:
#   110  the service was not seen Stopped within the limit
#   111  the service was not seen Running and stable within the limit
#   115  Windows returned an error, or the service was not found
#   119  a failover cluster manages the service
#   120  the task could not confirm that it is safe to proceed
#   121  the stop step found the service already stopped and left it stopped
# Each failure is logged with the elapsed time, the last observed state and
# when it was seen. The task never kills a service process.
#
# A stopped service stays stopped (HC10). The stop step asks for a stop only
# when it sees the service Running, with no running dependent service and no
# cluster managing it. The start step asks for a start only when this action
# stopped the service: the task sets its stop flag after the stop step passes,
# and passes it in as HCStopFlag. Ownership is checked again before each stop,
# start, start retry and recovery request.
$ErrorActionPreference = 'Stop';
$script:HCMaxSeconds = 3600;
$script:HCExitCode = 0;
$script:HCReached = $false;
$script:HCStateSeen = 'unknown';
$script:HCSeenAt = 'never';
$script:HCStartRequestedAt = -1;
$script:HCStartRetried = $false;
$script:HCStopRequested = $false;
$script:HCRefused = 0;
$script:HCClock = [Diagnostics.Stopwatch]::StartNew();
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
function Set-HCRefusal([int]$Code, [string]$Reason) {
    # Records a refusal. The step tag and the sentences that follow the reason
    # say what this step did and did not do.
    $script:HCRefused = $Code;
    $script:HCExitCode = $Code;
    if ($Target -eq 'Stopped') {
        $tail = ' The task did not stop it.';
        if ($Code -eq 121) { $tail = ' The task left it stopped.' };
        Write-HCServiceStatus ('FAILED with exit code ' + $Code + '. ' + $Reason + $tail) ($HCServiceLabel + ' stop');
    } elseif ($HCStopFlag -eq '1') {
        Write-HCServiceStatus ('FAILED with exit code ' + $Code + '. ' + $Reason + ' The task stopped this service and changed its logging settings. It did not start the service again. The task did not schedule a reset.') ($HCServiceLabel + ' start');
    } else {
        Write-HCServiceStatus ('FAILED with exit code ' + $Code + '. ' + $Reason + ' The task did not start it.') ($HCServiceLabel + ' start');
    };
};
function Test-HCRequestAllowed($Controller) {
    # Checks ownership again just before a stop, start, retry or recovery
    # request. A cluster can take over a service at any time.
    $code = Get-HCOwnership ([string]$Controller.ServiceName);
    if ($code -eq 0) { return $true };
    $reason = $script:HCReason;
    if ($code -eq 119 -and $Target -eq 'Running') { $reason = 'A failover cluster now manages this service.' };
    Set-HCRefusal $code $reason;
    return $false;
};
function Wait-HCServiceState($Controller, [string]$DesiredState) {
    # Sets HCReached. Returns when the state is reached, the limit passes or a
    # start retry is refused.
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
            # is made once more, after ownership is checked again. The limit
            # still runs from the first request.
            if ($DesiredState -eq 'Running' -and $state -eq 'Stopped' -and $script:HCStartRequestedAt -ge 0 -and -not $script:HCStartRetried -and ($elapsed - $script:HCStartRequestedAt) -ge 30) {
                $script:HCStartRetried = $true;
                if (-not (Test-HCRequestAllowed $Controller)) { return };
                Write-HCServiceStatus 'Still Stopped 30 seconds after the start request. Requesting the start once more';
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
    $s = Resolve-HCService $Name;
    if ($null -eq $s -and $script:HCMatches -gt 1) {
        Set-HCRefusal 120 $script:HCReason;
    } elseif ($null -eq $s) {
        throw 'Service not found';
    } else {
        $state = '';
        try { $s.Refresh(); $state = [string]$s.Status } catch { $state = '' };
        $script:HCSeenAt = [DateTime]::UtcNow.ToString('o');
        if ($state -eq '') {
            # An unreadable state is not evidence that the service is stopped.
            $script:HCStateSeen = 'unreadable';
            $s = $null;
            Set-HCRefusal 120 'The service state could not be read.';
        } else {
            $script:HCStateSeen = $state;
            Write-HCServiceStatus ('Requested ' + $Target + '; initial state=' + $state + '; limit=' + $script:HCMaxSeconds + ' seconds');
        };
        if ($null -ne $s -and $Target -eq 'Stopped') {
            $dependents = @();
            if ($state -eq 'Running') { $dependents = @(Get-HCRunningDependents $s) };
            if ($state -eq 'Stopped') {
                # Another action or person stopped it. This step returns 121, so
                # the task never sets its stop flag and never starts it.
                Set-HCRefusal 121 'The service was already stopped.';
            } elseif ($state -ne 'Running') {
                Set-HCRefusal 120 ('The service state is ' + $state + '.');
            } elseif ($dependents.Count -gt 0) {
                Set-HCRefusal 120 ('Running services depend on it: ' + ($dependents -join ', ') + '.');
            } elseif (Test-HCRequestAllowed $s) {
                # No -Force: Windows refuses to stop a service that others need.
                $script:HCStopRequested = $true;
                Stop-Service -InputObject $s -NoWait -ErrorAction Stop;
                Wait-HCServiceState $s 'Stopped';
                if ($script:HCReached) {
                    Write-HCServiceStatus ('Stopped for ' + $HCModule + '. The task starts it again after the settings change.') ($HCServiceLabel + ' stop');
                } else {
                    $script:HCExitCode = 110;
                };
            };
        } elseif ($null -ne $s) {
            if ($state -eq 'Running') {
                if ($HCStopFlag -eq '1') { Write-HCServiceStatus 'Already running. Nothing to start' };
            } elseif ($state -ne 'Stopped') {
                Set-HCRefusal 120 ('The service state is ' + $state + '.');
            } elseif ($HCStopFlag -ne '1') {
                # Only the action that stopped the service may start it.
                Set-HCRefusal 120 'This action has no record of stopping this service.';
            } elseif (Test-HCRequestAllowed $s) {
                Request-HCStart $s;
                Wait-HCServiceState $s 'Running';
                if (-not $script:HCReached -and $script:HCRefused -eq 0) { $script:HCExitCode = 111 };
            };
        };
    };
} catch {
    $failure = $_.Exception.Message;
    Write-HCServiceStatus ('ERROR: ' + $failure);
    $script:HCExitCode = 115;
    if ($null -ne $s -and $script:HCStopRequested) {
        # Recovery restores Running only when this step saw the service
        # Running and asked for the stop. It shares the same limit and never
        # waits past it.
        try {
            $s.Refresh();
            $script:HCReached = $true;
            if ($s.Status -eq 'StopPending') {
                Write-HCServiceStatus 'Recovery: waiting for the outstanding stop before restoring Running';
                Wait-HCServiceState $s 'Stopped';
            };
            if ($script:HCReached -and $s.Status -eq 'Stopped') {
                $owner = Get-HCOwnership ([string]$s.ServiceName);
                if ($owner -ne 0) {
                    throw ('Recovery refused with exit code ' + $owner + '. ' + $script:HCReason + ' The task stopped this service. It did not start it again');
                };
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
        # A refused start retry during recovery does not replace the original error.
        $script:HCExitCode = 115;
    } elseif ($null -ne $s) {
        # This step did not stop the service, so it does not start it.
        $s.Refresh();
        $script:HCStateSeen = $s.Status.ToString();
        $script:HCSeenAt = [DateTime]::UtcNow.ToString('o');
        Write-HCServiceStatus ('No recovery: this step did not stop the service; last state=' + $s.Status + '; operator intervention required');
    };
};
if ($script:HCExitCode -ne 0 -and $script:HCExitCode -ne $script:HCRefused) {
    Write-HCServiceStatus ('FAILED with exit code ' + $script:HCExitCode + ' after ' + (Get-HCElapsed) + ' seconds; last state=' + $script:HCStateSeen + ' seen at ' + $script:HCSeenAt);
    if ($script:HCExitCode -eq 110) {
        # The stop request stays with Windows, which accepts a start request
        # only for a stopped service. The task cannot wait past its limit, so
        # it leaves the service to the operator and the log says so.
        Write-HCServiceStatus 'The stop request is still outstanding. The service may stop later. This task will not start it again';
    };
};
exit $script:HCExitCode;
