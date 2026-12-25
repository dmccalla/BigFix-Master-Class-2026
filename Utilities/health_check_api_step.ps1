# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

param(
    [Parameter(Mandatory = $true)][ValidateSet('probe', 'login', 'post')][string]$HCStep,
    [string]$HCUrl,
    [string]$HCOutFile,
    [string]$LogPath
)

# BEGIN INLINE API STEP
# This body is embedded in the BES tasks by service_transition_commands.py.
# It runs around the steps that create a cleanup action through the API.
#
# Limits approved on 12-21-2026 as proposed Health Check policy.
# They are not measured values and not product documentation values.
#   probe  The Root Server API must answer within 15 minutes. Each request
#          has a 10-second timeout. After an unsuccessful attempt, check
#          the elapsed time before waiting 10 seconds to retry. No credentials
#          are sent. HTTP 401 is the expected answer and means the API is
#          answering. Any other answer, or none, means try again.
#   login  The task starts the command with runhidden, so it writes a result
#   post   marker to HCOutFile. This body waits at most 5 minutes for the
#          marker. At the limit it ends the command and what it started.
#          A BigFix override timeout was not used. In the lab on 12-21-2026
#          it ended the whole action with no exit code and no log line.
# Exit codes for the Console:
#   104  login failed. A timeout returns 107 and a missing result returns 1.
#   113  the Root Server API did not give the expected answer in time
#   114  the cleanup post did not succeed. Creation of the cleanup action
#          could not be confirmed, since a server can accept a post whose
#          answer is lost.
# Process matching reads command lines that can contain credentials.
# Do not log command lines. Retain only recognized status details from output.
$ErrorActionPreference = 'Stop';
$script:HCClock = [Diagnostics.Stopwatch]::StartNew();
$script:HCExitCode = 0;
if (-not $LogPath) {
    $LogPath = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'MasterClassWorkbench\ServiceTransitions.log';
};
function Write-HCApiStatus([string]$Message) {
    $entry = [DateTime]::UtcNow.ToString('o') + ' [API ' + $HCStep + '] ' + $Message;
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
function Read-HCOutput {
    # The command may still hold the file open, so read it with sharing.
    try {
        $stream = New-Object IO.FileStream -ArgumentList $HCOutFile, 'Open', 'Read', 'ReadWrite';
        try {
            return (New-Object IO.StreamReader -ArgumentList $stream).ReadToEnd();
        } finally {
            $stream.Dispose();
        };
    } catch {
        return '';
    };
};
function Get-HCStepProcess {
    # The command line names HCOutFile, which is unique to this step. The
    # command line also holds the password, so it is matched and never logged.
    return @(Get-CimInstance -ClassName Win32_Process -Filter ('Name=''cmd.exe''') | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($HCOutFile) });
};
if ($HCStep -eq 'probe') {
    $limit = 900;
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12;
    # This probe sends no credentials and accepts self-signed certificates.
    # HTTP 401 shows that the endpoint answered. It does not verify the
    # server's identity. Keep this callback out of authenticated requests.
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true };
    $answer = 'none';
    $nextLog = 0;
    Write-HCApiStatus ('Checking ' + $HCUrl + '; limit=' + $limit + ' seconds');
    while ($true) {
        try {
            $request = [Net.HttpWebRequest]::Create($HCUrl);
            $request.Method = 'GET';
            $request.Timeout = 10000;
            $request.ReadWriteTimeout = 10000;
            $request.KeepAlive = $false;
            $response = $request.GetResponse();
            $answer = 'HTTP ' + [int]$response.StatusCode;
            $response.Close();
        } catch {
            $failure = $_.Exception;
            while ($null -ne $failure -and -not ($failure -is [Net.WebException])) { $failure = $failure.InnerException };
            if ($null -ne $failure -and $null -ne $failure.Response) {
                $answer = 'HTTP ' + [int]$failure.Response.StatusCode;
                $failure.Response.Close();
            } elseif ($null -ne $failure) {
                $answer = $failure.Status.ToString() + ': ' + $failure.Message;
            } else {
                $answer = $_.Exception.Message;
            };
        };
        if ($answer -eq 'HTTP 401') {
            Write-HCApiStatus ('The API answered HTTP 401 after ' + (Get-HCElapsed) + ' seconds');
            break;
        };
        if ($script:HCClock.Elapsed.TotalSeconds -ge $limit) {
            Write-HCApiStatus ('Limit of ' + $limit + ' seconds reached; last answer=' + $answer);
            $script:HCExitCode = 113;
            break;
        };
        if ($script:HCClock.Elapsed.TotalSeconds -ge $nextLog) {
            Write-HCApiStatus ('Waiting for the API; last answer=' + $answer + '; elapsed=' + (Get-HCElapsed) + ' seconds');
            $nextLog = $script:HCClock.Elapsed.TotalSeconds + 30;
        };
        Start-Sleep -Seconds 10;
    };
} else {
    $limit = 300;
    $failCode = if ($HCStep -eq 'login') { 104 } else { 114 };
    $text = '';
    $result = '';
    $nextCheck = 10;
    while ($true) {
        $text = Read-HCOutput;
        if ($text.Contains('__HC_STEP_OK__')) { $result = 'ok'; break };
        if ($text.Contains('__HC_STEP_FAILED__')) { $result = 'failed'; break };
        $elapsed = $script:HCClock.Elapsed.TotalSeconds;
        if ($elapsed -ge $limit) { $result = 'limit'; break };
        if ($elapsed -ge $nextCheck) {
            # A command that ended without writing a marker will not write one.
            if ((Get-HCStepProcess).Count -eq 0) {
                $text = Read-HCOutput;
                if ($text.Contains('__HC_STEP_OK__')) { $result = 'ok' } elseif ($text.Contains('__HC_STEP_FAILED__')) { $result = 'failed' } else { $result = 'gone' };
                break;
            };
            $nextCheck = $elapsed + 10;
        };
        Start-Sleep -Seconds 1;
    };
    if ($result -eq 'limit') {
        foreach ($step in (Get-HCStepProcess)) {
            foreach ($child in @(Get-CimInstance -ClassName Win32_Process -Filter ('ParentProcessId=' + $step.ProcessId))) {
                Stop-Process -Id $child.ProcessId -Force -ErrorAction SilentlyContinue;
            };
            Stop-Process -Id $step.ProcessId -Force -ErrorAction SilentlyContinue;
        };
        $left = (Get-HCStepProcess).Count;
        Write-HCApiStatus ('Ended the ' + $HCStep + ' command at the ' + $limit + ' second limit; commands still running=' + $left);
    };
    # The count of left-out lines shows whether the command said anything
    # about a password, without logging what it said.
    $all = @($text -split '\r?\n' | Where-Object { $_.Trim() -and $_ -notmatch '__HC_STEP_' });
    $hidden = @($all | Where-Object { $_ -match 'password' }).Count;
    $lines = @($all | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^(Login failed: HTTP [0-9]{3}|curl: \([0-9]+\) The requested URL returned error: [0-9]{3})$' } | Select-Object -Last 10);
    $detail = if ($lines.Count -gt 0) { 'output: ' + ($lines -join ' | ') } else { 'no output lines' };
    if ($hidden -gt 0) { $detail = $detail + '; lines left out because they mention a password=' + $hidden };
    if ($result -eq 'ok') {
        $id = [regex]::Match($text, '<ID>(\d+)</ID>');
        $created = if ($id.Success) { '; cleanup action ID=' + $id.Groups[1].Value } else { '' };
        Write-HCApiStatus ('The ' + $HCStep + ' succeeded after ' + (Get-HCElapsed) + ' seconds' + $created);
    } else {
        # A timed-out post can still have created a reset. Always return the post outcome first.
        $script:HCExitCode = if ($HCStep -eq 'post') { $failCode } elseif ($result -eq 'limit') { 107 } elseif ($result -eq 'gone') { 1 } else { $failCode };
        $why = if ($result -eq 'failed') { 'returned an error' } elseif ($result -eq 'limit') { 'did not finish within ' + $limit + ' seconds' } else { 'ended without a result' };
        # The FAILED line below gives the elapsed time.
        Write-HCApiStatus ('The ' + $HCStep + ' ' + $why + '; ' + $detail);
        if ($HCStep -eq 'post') {
            Write-HCApiStatus 'Creation of the cleanup action could not be confirmed';
        };
    };
    Remove-Item -LiteralPath $HCOutFile -Force -ErrorAction SilentlyContinue;
};
if ($script:HCExitCode -ne 0) {
    Write-HCApiStatus ('FAILED with exit code ' + $script:HCExitCode + ' after ' + (Get-HCElapsed) + ' seconds');
};
exit $script:HCExitCode;
