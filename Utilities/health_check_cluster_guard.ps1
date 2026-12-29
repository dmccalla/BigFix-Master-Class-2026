# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

param(
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$HCServiceLabel = 'Service',
    [string]$HCModule = 'Health Check logging',
    [string]$HCHadr = '0',
    [string]$LogPath
)

# BEGIN INLINE CLUSTER FUNCTIONS
# These functions are embedded in the BES tasks by service_transition_commands.py.
# The cluster check below and the service body both use them. They only read.
#
# BigFix documents a Windows failover cluster for its server services
# (Configuring HA and DR on Windows, BigFix 11.0). A Generic Service cluster
# resource names the Windows service it controls. A Health Check task must not
# stop, start or reconfigure a service that a cluster controls, on the active or
# a standby node. Changes to those services stay with the customer's
# administrators.
#
# Exit codes for the Console:
#   119  a failover cluster manages the service
#   120  the task could not confirm that it is safe to proceed
#   121  the service was already stopped; the task does not start it
# There is no override. Each refusal is written to ServiceTransitions.log.
$ErrorActionPreference = 'Stop';
$script:HCReason = '';
$script:HCMatches = 0;
if (-not $LogPath) {
    $LogPath = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'MasterClassWorkbench\ServiceTransitions.log';
};
function Write-HCServiceStatus([string]$Message, [string]$Tag = $Name) {
    # The entry goes straight to the console, not to the function output. A
    # function that logs and then returns a result must return only the result.
    $entry = [DateTime]::UtcNow.ToString('o') + ' [' + $Tag + '] ' + $Message;
    [Console]::Out.WriteLine($entry);
    try {
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($LogPath));
        [IO.File]::AppendAllText($LogPath, $entry + [Environment]::NewLine);
    } catch {
        Write-Warning ('Cannot write service status log: ' + $_.Exception.Message);
    };
};
function Resolve-HCService([string]$ServiceName) {
    # The tasks name some services by service name and some by display name.
    # Both lookups run. The name must resolve to exactly one service.
    $found = @(@(Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) + @(Get-Service -DisplayName $ServiceName -ErrorAction SilentlyContinue) | Where-Object { $null -ne $_ });
    $names = @($found | ForEach-Object { [string]$_.ServiceName } | Sort-Object -Unique);
    $script:HCMatches = $names.Count;
    if ($names.Count -eq 1) { return $found[0] };
    if ($names.Count -eq 0) {
        $script:HCReason = 'No service matches the name ' + $ServiceName + '.';
    } else {
        $script:HCReason = 'More than one service matches the name ' + $ServiceName + ': ' + ($names -join ', ') + '.';
    };
    return $null;
};
function Get-HCOwnership([string]$ServiceName) {
    # Returns 0 when no failover cluster manages the service, 119 when one does
    # and 120 when that cannot be confirmed. Sets HCReason. The first rule that
    # applies decides:
    #   1. A Generic Service resource names the service, in the cluster resource
    #      list or in the cluster registry: 119, on the active or a standby node.
    #   2. The Cluster service is not installed but the HADR Client setting is 1: 120.
    #      BigFix HADR sets it on both servers, so this may be a standby
    #      server without clustering.
    #   3. The Cluster service is not installed: 0.
    #   4. The Cluster service is not running, cannot be checked, or its resource
    #      list cannot be read: 120. Finding nothing in the registry cannot clear it.
    #   5. A Generic Service resource has no readable service name, or the list and
    #      the registry disagree: 120.
    #   6. Otherwise the whole list was read and no resource names the service: 0.
    $wanted = $ServiceName.Trim().ToLowerInvariant();
    $regNames = @();
    $regBlank = $false;
    $regFound = $false;
    $regError = $false;
    try {
        if (Test-Path -LiteralPath 'HKLM:\Cluster\Resources') {
            $regFound = $true;
            foreach ($key in @(Get-ChildItem -LiteralPath 'HKLM:\Cluster\Resources')) {
                if ([string](Get-ItemProperty -LiteralPath $key.PSPath).Type -eq 'Generic Service') {
                    $value = '';
                    try { $value = [string](Get-ItemProperty -LiteralPath ($key.PSPath + '\Parameters')).ServiceName } catch { $value = '' };
                    if ($value.Trim() -eq '') { $regBlank = $true } else { $regNames += $value.Trim().ToLowerInvariant() };
                };
            };
        };
    } catch {
        $regError = $true;
    };
    $clusState = 'Absent';
    try {
        $clus = Get-Service -Name 'ClusSvc' -ErrorAction Stop;
        $clusState = [string]$clus.Status;
    } catch {
        if ([string]$_.CategoryInfo.Category -ne 'ObjectNotFound') { $clusState = 'Unknown' };
    };
    $listNames = @();
    $listBlank = $false;
    $listRead = $false;
    if ($clusState -eq 'Running') {
        try {
            foreach ($resource in @(Get-CimInstance -Namespace 'root/MSCluster' -ClassName 'MSCluster_Resource' -ErrorAction Stop)) {
                if ([string]$resource.Type -eq 'Generic Service') {
                    $value = '';
                    try { $value = [string]$resource.PrivateProperties.ServiceName } catch { $value = '' };
                    if ($value.Trim() -eq '') { $listBlank = $true } else { $listNames += $value.Trim().ToLowerInvariant() };
                };
            };
            $listRead = $true;
        } catch {
            $listRead = $false;
        };
    };
    if (($regNames -contains $wanted) -or ($listNames -contains $wanted)) {
        $script:HCReason = 'A failover cluster manages this service.';
        return 119;
    };
    if ($clusState -eq 'Absent') {
        if ($HCHadr -eq '1') {
            $script:HCReason = 'The HADR Client setting is on, but no failover cluster is installed.';
            return 120;
        };
        return 0;
    };
    if ($clusState -eq 'Unknown') {
        $script:HCReason = 'The Cluster service could not be checked.';
        return 120;
    };
    if ($clusState -ne 'Running') {
        $script:HCReason = 'The Cluster service is installed but not running. Its state is ' + $clusState + '.';
        return 120;
    };
    if (-not $listRead) {
        $script:HCReason = 'The cluster resource list could not be read.';
        return 120;
    };
    if ($listBlank -or $regBlank) {
        $script:HCReason = 'A cluster resource has no readable service name.';
        return 120;
    };
    if ($regError) {
        $script:HCReason = 'The cluster registry could not be read.';
        return 120;
    };
    if ($regFound -and ((@($regNames | Sort-Object -Unique) -join '|') -ne (@($listNames | Sort-Object -Unique) -join '|'))) {
        $script:HCReason = 'The cluster resource list and the cluster registry disagree.';
        return 120;
    };
    return 0;
};
function Get-HCRunningDependents($Service) {
    # Names of the services that depend on this one and are not stopped. The
    # task does not stop a service that others still need. A service with no
    # dependents returns an empty list. No list at all means it could not be read.
    try {
        $all = $Service.DependentServices;
        if ($null -eq $all) { return @('(the dependent services could not be read)') };
        return @(@($all) | Where-Object { $null -ne $_ -and [string]$_.Status -ne 'Stopped' } | ForEach-Object { [string]$_.ServiceName });
    } catch {
        return @('(the dependent services could not be read)');
    };
};

# BEGIN INLINE CLUSTER GUARD
# The check a task runs before its first change for a service: a log backup or
# clear, a setting, a registry change, a file move or delete, an API step or a
# service request. It runs again first in every scheduled reset, so a reset that
# runs later checks again. The service body checks ownership again before each
# stop, start, retry and recovery.
$HCGuardCode = 0;
try {
    $s = Resolve-HCService $Name;
    if ($null -eq $s) {
        $HCGuardCode = 120;
    } else {
        $HCGuardCode = Get-HCOwnership ([string]$s.ServiceName);
        if ($HCGuardCode -eq 0) {
            $s.Refresh();
            $state = [string]$s.Status;
            if ($state -eq 'Stopped') {
                $HCGuardCode = 121;
                $script:HCReason = 'The service was already stopped. The task did not start it.';
            } elseif ($state -ne 'Running') {
                $HCGuardCode = 120;
                $script:HCReason = 'The service state is ' + $state + '.';
            } else {
                $dependents = @(Get-HCRunningDependents $s);
                if ($dependents.Count -gt 0) {
                    $HCGuardCode = 120;
                    $script:HCReason = 'Running services depend on it: ' + ($dependents -join ', ') + '.';
                };
            };
        };
    };
} catch {
    $HCGuardCode = 120;
    $script:HCReason = 'The check failed: ' + $_.Exception.Message;
};
if ($HCGuardCode -eq 0) {
    Write-HCServiceStatus 'Passed. No failover cluster manages this service, and it is running.' ($HCServiceLabel + ' cluster check');
} else {
    Write-HCServiceStatus ('FAILED with exit code ' + $HCGuardCode + '. ' + $script:HCReason + ' No logging settings were changed for this service by this attempt.') ($HCServiceLabel + ' cluster check');
};
exit $HCGuardCode;
