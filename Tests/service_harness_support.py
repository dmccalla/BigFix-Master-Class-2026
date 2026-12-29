# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Run the shipped PowerShell against a fake service, cluster and clock.

No real service, cluster or registry is touched. The harness defines functions
named after the cmdlets the bodies call. A function takes precedence over a
cmdlet of the same name, so the production body runs unchanged except for its
clock and its final exit.

Scenario keys:

- initial, stopAfter, startAfter, ignoreStarts, failStart, failBeforeStop,
  lateStop, unexpectedRunning, failAfterStop, pidChangeAt, missing,
  displayOnly: the fake service, as before HC10.
- duplicate: the display name lookup finds a second, different service.
- stateError: reading the fake service state fails.
- dependents: services that depend on the fake, as [{"name", "status"}].
- dependentsError: reading the dependent services fails.
- clusSvc: "absent" (default), a service state such as "Running", or "error".
- clusterList: Generic Service resources in the cluster resource list, as
  [{"type", "service"}]. listError makes the list unreadable.
- registry: the same resources under HKLM\\Cluster\\Resources. Leave it out
  when the cluster registry is absent. registryError makes it unreadable.
- takeOverAt: from this virtual second a cluster resource names the fake.
- takeOverOnStop: a cluster resource names the fake once a stop is requested.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from Utilities.service_transition_commands import powershell_body

POWERSHELL = shutil.which("powershell.exe") or shutil.which("pwsh")
SERVICE_EXIT = "exit $script:HCExitCode;"
GUARD_EXIT = "exit $HCGuardCode;"
LIMIT = 3600

HARNESS = r"""
$script:virtualSeconds = 0;
$script:starts = 0;
$script:stops = 0;
$script:stopAt = [int]$scenario.stopAfter;
$script:startAt = [int]$scenario.startAfter;
$script:ackAt = -1;
$script:takenOver = $false;
$script:fake = [pscustomobject]@{Status=[string]$scenario.initial; ServiceName='FakeService'};
$script:fake | Add-Member ScriptProperty DependentServices {
    # PowerShell turns a failing script property into nothing, as it does for a
    # .NET property it cannot read. An empty list is returned as a list.
    if ($scenario.dependentsError) { throw 'Synthetic dependent lookup failure' };
    ,([object[]]@($scenario.dependents | Where-Object { $null -ne $_ } | ForEach-Object {
        [pscustomobject]@{ServiceName=[string]$_.name; Status=[string]$_.status}
    }));
};
$script:fake | Add-Member ScriptMethod Refresh {
    if ($scenario.stateError) { throw 'Synthetic state read failure' };
    # lateStop: the stop was accepted but the state still reads Running for a while.
    if ($script:ackAt -ge 0 -and $this.Status -eq 'Running' -and $script:virtualSeconds -ge $script:ackAt) {
        $this.Status = 'Stopped';
        $script:ackAt = -1;
    };
    if ($this.Status -eq 'StopPending' -and $script:virtualSeconds -ge $script:stopAt) {
        $this.Status = 'Stopped';
    };
    if ($this.Status -eq 'StartPending' -and $script:virtualSeconds -ge $script:startAt) {
        $this.Status = 'Running';
    };
};
$script:fake | Add-Member ScriptMethod Start {
    $script:starts++;
    if ($scenario.failStart) { throw 'Synthetic start rejected' };
    # ignoreStarts: Windows accepts the request but the service stays Stopped.
    if ($script:starts -le [int]$scenario.ignoreStarts) { return };
    if ($this.Status -eq 'StopPending') { throw 'Started before shutdown completed' };
    $this.Status = 'StartPending';
    $script:startAt = $script:virtualSeconds + [int]$scenario.startAfter;
};
$script:other = [pscustomobject]@{Status='Running'; ServiceName='OtherService'};
function New-NotFound([string]$Name) {
    $exception = New-Object Exception ('Cannot find any service with service name ' + $Name);
    throw (New-Object System.Management.Automation.ErrorRecord($exception, 'NoServiceFoundForGivenName', 'ObjectNotFound', $Name));
};
function Get-Service {
    param($Name, $DisplayName, $ErrorAction);
    if ($Name -eq 'ClusSvc') {
        $clus = if ($scenario.clusSvc) { [string]$scenario.clusSvc } else { 'absent' };
        if ($clus -eq 'absent') { New-NotFound 'ClusSvc' };
        if ($clus -eq 'error') { throw 'Synthetic service lookup failure' };
        return [pscustomobject]@{Status=$clus; ServiceName='ClusSvc'};
    };
    if ($DisplayName -and $scenario.duplicate) { return $script:other };
    if (-not $scenario.missing -and (($Name -and -not $scenario.displayOnly) -or ($DisplayName -and $scenario.displayOnly))) { $script:fake };
};
function Stop-Service {
    param($InputObject, [switch]$Force, [switch]$NoWait, $ErrorAction);
    if (-not $NoWait) { throw 'Blocking stop is forbidden by the harness' };
    if ($Force) { throw 'A forced stop is forbidden by HC10' };
    $script:stops++;
    if ($scenario.takeOverOnStop) { $script:takenOver = $true };
    if ($scenario.failBeforeStop) { throw 'Synthetic stop rejected' };
    if ($scenario.lateStop) {
        $script:ackAt = $script:virtualSeconds + [int]$scenario.lateStop;
    } else {
        $InputObject.Status = if ($scenario.unexpectedRunning) { 'Running' } else { 'StopPending' };
    };
    if ($scenario.failAfterStop) { throw 'Synthetic error after stop accepted' };
};
function Test-HCTakenOver {
    return ($script:takenOver -or ($scenario.takeOverAt -and $script:virtualSeconds -ge [int]$scenario.takeOverAt));
};
function Get-CimInstance {
    param($Namespace, $ClassName, $Filter, $ErrorAction);
    if ($ClassName -eq 'MSCluster_Resource') {
        if ($scenario.listError) { throw 'Synthetic cluster list failure' };
        $list = @($scenario.clusterList | Where-Object { $null -ne $_ } | ForEach-Object {
            [pscustomobject]@{Type=[string]$_.type; PrivateProperties=[pscustomobject]@{ServiceName=[string]$_.service}}
        });
        if (Test-HCTakenOver) { $list += [pscustomobject]@{Type='Generic Service'; PrivateProperties=[pscustomobject]@{ServiceName='FakeService'}} };
        return $list;
    };
    # pidChangeAt: the service process is replaced, as a crash and restart would.
    $id = if ($scenario.pidChangeAt -and $script:virtualSeconds -ge [int]$scenario.pidChangeAt) { 2000 } else { 1000 };
    [pscustomobject]@{ProcessId=$id};
};
function Get-HCRegistryResources {
    $items = @($scenario.registry | Where-Object { $null -ne $_ });
    if (Test-HCTakenOver) { $items += [pscustomobject]@{type='Generic Service'; service='FakeService'} };
    return $items;
};
function Test-Path {
    param($LiteralPath);
    if ($LiteralPath -ne 'HKLM:\Cluster\Resources') { throw ('Unexpected path ' + $LiteralPath) };
    return ($null -ne $scenario.registry -or $scenario.registryError);
};
function Get-ChildItem {
    param($LiteralPath);
    if ($scenario.registryError) { throw 'Synthetic registry failure' };
    $index = 0;
    foreach ($item in @(Get-HCRegistryResources)) {
        [pscustomobject]@{PSPath=('fake:' + $index)};
        $index++;
    };
};
function Get-ItemProperty {
    param($LiteralPath);
    $parts = ([string]$LiteralPath).Substring(5).Split('\');
    $item = @(Get-HCRegistryResources)[[int]$parts[0]];
    if ($parts.Count -gt 1) {
        if ([string]$item.service -eq '') { throw 'No Parameters key' };
        return [pscustomobject]@{ServiceName=[string]$item.service};
    };
    return [pscustomobject]@{Type=[string]$item.type};
};
function Start-Sleep {
    param([int]$Seconds);
    $script:virtualSeconds += $Seconds;
    if ($script:virtualSeconds -gt 7200) { throw 'Harness detected an endless wait' };
};
function New-TestClock {
    $watch = [pscustomobject]@{Started=$script:virtualSeconds};
    $watch | Add-Member ScriptProperty Elapsed {
        [TimeSpan]::FromSeconds($script:virtualSeconds - $this.Started);
    };
    return $watch;
};
$script:HCResultCode = -1;
& { __BODY__ };
$result = [pscustomobject]@{
    code=$script:HCResultCode; state=$script:fake.Status;
    starts=$script:starts; stops=$script:stops; seconds=$script:virtualSeconds;
};
Write-Output ('__HC_RESULT__' + ($result | ConvertTo-Json -Compress));
"""


def prepare_body(body: str) -> str:
    """Swap the clock and keep the exit code instead of ending the process."""
    # Substitute only the monotonic clock. All transition and recovery code is
    # the exact production body; fake Start-Sleep advances virtual time.
    body = body.replace("[Diagnostics.Stopwatch]::StartNew()", "(New-TestClock)")
    exits = [text for text in (SERVICE_EXIT, GUARD_EXIT) if text in body]
    assert len(exits) == 1 and body.count(exits[0]) == 1
    keep = (
        "$script:HCResultCode = $script:HCExitCode;"
        if exits[0] == SERVICE_EXIT
        else "$script:HCResultCode = $HCGuardCode;"
    )
    return body.replace(exits[0], keep)


def run_powershell(script: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def scenario_source(tmp_path: Path, scenario: dict) -> str:
    values = {
        "initial": "Running",
        "stopAfter": 0,
        "startAfter": 0,
        "ignoreStarts": 0,
        **scenario,
    }
    log = tmp_path / "ServiceTransitions.log"
    ps_log = str(log).replace("'", "''")
    scenario_json = json.dumps(values).replace("'", "''")
    return f"$scenario = '{scenario_json}' | ConvertFrom-Json;\n$LogPath = '{ps_log}';\n"


def run_transition(
    tmp_path: Path,
    target: str,
    *,
    shipped_body: str | None = None,
    hadr: str = "0",
    stop_flag: str = "1",
    **scenario,
):
    """Run a stop, a start or the cluster check. Returns the outcome and the log."""
    body = shipped_body or powershell_body(
        "FakeService", target, hadr=hadr, stop_flag=stop_flag
    )
    source = scenario_source(tmp_path, scenario) + HARNESS.replace(
        "__BODY__", prepare_body(body)
    )
    script = tmp_path / "harness.ps1"
    script.write_text(source, encoding="utf-8")
    result = run_powershell(script)
    assert result.returncode == 0, result.stdout + result.stderr
    summary = next(
        line.removeprefix("__HC_RESULT__")
        for line in result.stdout.splitlines()
        if line.startswith("__HC_RESULT__")
    )
    outcome = json.loads(summary)
    outcome["ok"] = outcome["code"] == 0
    log = tmp_path / "ServiceTransitions.log"
    return outcome, (log.read_text(encoding="utf-8") if log.exists() else "")
