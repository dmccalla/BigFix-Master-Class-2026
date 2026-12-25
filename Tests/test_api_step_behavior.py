# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Execute the shipped API step PowerShell with a fake clock and a local server.

The API step runs around each cleanup post in the logging tasks. Limits
approved on 12-21-2026: 15 minutes for the Root Server API to
answer, 5 minutes each for the login and the post. A fake Start-Sleep
advances virtual time, so the limits are reached in seconds. The web server
and the cmd.exe processes are real and local. No BigFix server is used.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from Utilities.service_transition_commands import api_step_body

POWERSHELL = shutil.which("powershell.exe")
pytestmark = pytest.mark.skipif(not POWERSHELL, reason="Windows PowerShell is required")
EXIT = "exit $script:HCExitCode;"

HARNESS = r"""
$script:virtualSeconds = 0;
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
$result = [pscustomobject]@{code=$script:HCResultCode; seconds=$script:virtualSeconds};
Write-Output ('__HC_RESULT__' + ($result | ConvertTo-Json -Compress));
"""


def run_step(
    tmp_path: Path, step: str, value: str, probe_limit: int | None = None
) -> tuple[dict, str]:
    log = tmp_path / "ServiceTransitions.log"
    # The shipped body doubles braces for BigFix. Undo that to run it here.
    body = api_step_body(step, value).replace("{{", "{")
    if probe_limit is not None:
        assert body.count("$limit = 900;") == 1
        body = body.replace("$limit = 900;", f"$limit = {probe_limit};")
    body = body.replace("[Diagnostics.Stopwatch]::StartNew()", "(New-TestClock)")
    assert body.count(EXIT) == 1
    body = body.replace(EXIT, "$script:HCResultCode = $script:HCExitCode;")
    script = tmp_path / "harness.ps1"
    log_text = str(log).replace("'", "''")
    script.write_text(
        f"$LogPath = '{log_text}';\n" + HARNESS.replace("__BODY__", body),
        encoding="utf-8",
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    summary = next(
        line.removeprefix("__HC_RESULT__")
        for line in result.stdout.splitlines()
        if line.startswith("__HC_RESULT__")
    )
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    return json.loads(summary), text


class FakeApi:
    """A local server that answers with a list of status codes, the last repeated."""

    def __init__(self, statuses: list[int]):
        self.statuses = list(statuses)
        self.headers: list[dict] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (http.server naming)
                owner.headers.append(dict(self.headers))
                code = (
                    owner.statuses.pop(0)
                    if len(owner.statuses) > 1
                    else owner.statuses[0]
                )
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/login"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def test_probe_passes_on_http_401_and_sends_no_credentials(tmp_path):
    with FakeApi([401]) as api:
        result, log = run_step(tmp_path, "probe", api.url)
    assert result == {"code": 0, "seconds": 0}
    assert "The API answered HTTP 401 after 0 seconds" in log
    assert api.headers and not any("Authorization" in h for h in api.headers)


def test_probe_waits_through_server_errors(tmp_path):
    with FakeApi([503, 500, 401]) as api:
        result, log = run_step(tmp_path, "probe", api.url)
    assert result == {"code": 0, "seconds": 20}
    assert "last answer=HTTP 503" in log


def test_probe_treats_any_other_answer_as_not_ready(tmp_path):
    # HTTP 200 without credentials is not what a BigFix API gives.
    with FakeApi([200]) as api:
        result, log = run_step(tmp_path, "probe", api.url)
    assert result["code"] == 113 and result["seconds"] >= 900
    assert "Limit of 900 seconds reached; last answer=HTTP 200" in log
    assert "FAILED with exit code 113" in log


def test_probe_with_no_server_fails_at_the_limit(tmp_path):
    with FakeApi([401]) as api:
        url = api.url
    # The server is closed now, so every request is refused. Windows takes
    # about 2 seconds to refuse each one, so use a 60 second limit here. The
    # 900 second limit is covered by the HTTP 200 test.
    result, log = run_step(tmp_path, "probe", url, probe_limit=60)
    assert result["code"] == 113 and result["seconds"] >= 60
    assert "ConnectFailure" in log


def _out_file(tmp_path: Path, content: str | None) -> Path:
    folder = tmp_path / "with space"
    folder.mkdir()
    out = folder / "HC_api_step.txt"
    if content is not None:
        out.write_text(content, encoding="utf-8")
    return out


def test_post_success_logs_the_cleanup_action_id_and_removes_the_file(tmp_path):
    out = _out_file(
        tmp_path,
        "<BESAPI><Action><ID>4321</ID></Action></BESAPI>\r\n__HC_STEP_OK__\r\n",
    )
    result, log = run_step(tmp_path, "post", str(out))
    assert result["code"] == 0
    assert "cleanup action ID=4321" in log
    assert not out.exists()


def test_login_failure_logs_the_error_without_password_lines(tmp_path):
    out = _out_file(
        tmp_path,
        "Using --password=Secret123 for bigfix\r\nLogin failed: HTTP 401\r\nAuthorization: Bearer hidden-token\r\n"
        "__HC_STEP_FAILED__\r\n",
    )
    result, log = run_step(tmp_path, "login", str(out))
    assert result["code"] == 104
    assert "Login failed: HTTP 401" in log
    assert "Secret123" not in log and "hidden-token" not in log
    # The count says a line was left out, without logging it.
    assert "lines left out because they mention a password=1" in log
    assert "FAILED with exit code 104" in log


def test_login_failure_with_no_output_says_so(tmp_path):
    # Seen in the lab on 12-21-2026: a failed iem login -q left no logged
    # output. The log must say that rather than end at "output:".
    out = _out_file(tmp_path, "__HC_STEP_FAILED__\r\n")
    result, log = run_step(tmp_path, "login", str(out))
    assert result["code"] == 104
    assert "The login returned an error; no output lines" in log
    assert "left out" not in log


def test_post_failure_says_creation_could_not_be_confirmed(tmp_path):
    out = _out_file(
        tmp_path,
        "curl: (22) The requested URL returned error: 500\r\n__HC_STEP_FAILED__\r\n",
    )
    result, log = run_step(tmp_path, "post", str(out))
    assert result["code"] == 114
    assert "returned error: 500" in log
    assert "Creation of the cleanup action could not be confirmed" in log


def test_command_that_ended_without_a_marker_is_reported(tmp_path):
    out = _out_file(tmp_path, None)
    result, log = run_step(tmp_path, "login", str(out))
    assert result["code"] == 1 and result["seconds"] == 10
    assert "ended without a result" in log


@pytest.mark.parametrize("step,code", [("login", 107), ("post", 114)])
def test_command_still_running_at_the_limit_is_ended(tmp_path, step, code):
    out = _out_file(tmp_path, None)
    # Same shape as the task: cmd.exe writes to the result file and starts a
    # child that keeps running. The out path is in cmd.exe's command line.
    child = subprocess.Popen(
        f'cmd.exe /C "ping -n 600 127.0.0.1 > "{out}""',
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        result, log = run_step(tmp_path, step, str(out))
        assert result["code"] == code and result["seconds"] >= 300
        assert (
            f"Ended the {step} command at the 300 second limit; commands still running=0"
            in log
        )
        assert child.wait(timeout=30) is not None
        left = subprocess.run(
            [
                POWERSHELL,
                "-NoProfile",
                "-Command",
                f"@(Get-CimInstance Win32_Process -Filter 'ParentProcessId={child.pid}').Count",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
        )
        # The ping started by cmd.exe was ended too.
        assert left.stdout.strip() == "0", left.stdout + left.stderr
    finally:
        if child.poll() is None:
            child.kill()
