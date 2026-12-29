# Windows Service Restarts

Agree on restart windows for capture and reset. Record the computer,
service, original settings and action ID. Check each target before
leaving the action unattended. Assign someone to check the files,
service state and scheduled reset at the end.

## Capture, reset and restore

- **Enable** saves custom settings before applying the capture settings.
  A second Enable during that capture keeps the original copy.
- **Reset** applies factory defaults. The scheduled reset belongs to its
  capture ID. **POST HEALTH CHECK ONLY** can end that capture early.
  A completed reset keeps the custom copy. A reset restarts the service
  if a setting must change or an earlier restart remains unfinished.
- **Restore Custom** is a separate manual action. After the capture closes,
  check which settings were saved and whether the owner wants them back.
  A later run that starts at factory defaults can leave an older copy in
  place. Restoring it may re-enable diagnostic logging.

Before importing new tasks, finish older captures with the task versions
that started them. Verify settings and stop any remaining older Disable
actions for those targets. Exit 117 detects only some earlier captures.
The computer cannot identify every open action in the Console.

## Limits and action results

Check each target in the Console for both status and exit code.
**Failed** with **-1** means a prompt was not confirmed. An answer
can be blank or invalid. The code alone cannot establish intent.
A successful action can retain a native command code. An action
that started no process can have no code.

| Step | Limit | What to check |
|---|---|---|
| Cluster check | On error | 119, 120 or 121. Nothing changed for that service. See Cluster check. |
| Windows stop | 60 minutes | 110. The service may stop later. Resolve the transition before another action. |
| Windows start | 60 minutes | 111. The same process must remain Running for 10 seconds. A start still at Stopped after 30 seconds gets one retry. |
| Windows service request | On error | 115. Check the service name, installation and Windows error. |
| Root Server API readiness | 15 minutes | 113. Confirm the service and API are available. |
| API login | 5 minutes | 104 for failed login, 107 for timeout, 1 for missing result. Check the result and account before another attempt. Login is attempted once. |
| Post the scheduled reset | 5 minutes | 114. Creation is unconfirmed. Check the Console before posting another reset. |

Read `%ProgramData%\MasterClassWorkbench\ServiceTransitions.log` and the BigFix Client
log for the affected action. The helper logs progress every 30 seconds
during a service transition. It never kills a service. A login or post
timeout ends the command. It cannot cancel work the server already accepted.

## Cluster check

Approved 12-29-2026 (HC10). Each action checks a service before its
first change to that service. The check changes nothing.

- **119** A failover cluster manages the service.
- **120** The task could not confirm that it is safe to proceed. A
  pending, paused or unreadable state, a running dependent service and
  an unreadable cluster all give 120.
- **121** The service was already stopped. The task never starts it.

A start runs only after the same action stopped the service. The stop
step sets the `hcStopped_<key>` action parameter and the start reads it.
Only settings and registry writes sit between them. If a write fails,
the action ends and the service stays stopped. The stop line in
ServiceTransitions.log names it, with no start line after it.

A reset keeps the check result in `hcGuard_<key>_reset`. It skips its
changes when the check did not pass and ends with that code.

## Failures and recovery

1. Check the service first. If it remains pending, follow the site's
   service recovery procedure. Verify it is running before retrying.
2. Check the reset target and the capture ID in its relevance against
   the Enable action ID. A title alone cannot identify the capture.
3. Check the actual settings and files. If the capture must end
   and the reset is missing or failed, get restart approval and use
   the matching POST task. Verify the resulting settings and service.
4. For 116, keep the unsupported registry type intact. For 117,
   a saved value lacks its type. Reconcile the original values and types
   with the owner before proceeding. Never guess the registry type.

For FillDB performance, a factory reset clears the performance log path.
Verify that the performance file has stopped growing and FillDB is running.
Keep the completed log and its rollover files.

## Maintaining the task definitions

The readable sources are `Utilities/health_check_service_transition.ps1`
and `Utilities/health_check_cluster_guard.ps1`.
Regenerate its inline copies from the application directory with
`python Utilities/service_transition_commands.py`. Each BES task is self-contained.
Generated cleanup actions embed the same controller. Import corrected task
definitions before new executions and review previously issued cleanup
actions separately. Repository edits do not rewrite existing action scripts.

## Verification

Run these checks from the application directory.

```powershell
python -m pytest Tests/test_task_service_restarts.py Tests/test_service_transition_behavior.py Tests/test_cluster_guard_behavior.py Tests/test_cluster_guard_task_contracts.py
```
The behavior tests run native PowerShell against fake services and a virtual
clock. They cover a 22-minute stop, a start longer than five minutes, late-stop
recovery, failed recovery, and failure exit codes after successful recovery.
Both direct and generated action commands are exercised.

In the lab, verify the target identity and initial service and logging state.
Exercise Enable twice, scheduled and manual reset, and Restore Custom.
Check the service, settings, registry types, capture markers and restart count.
Verify a second reset makes no further change. Test blank and invalid
confirmations as well as Y and N. Verify both status and code in the Console. A simulated long transition is not a
measured lab restart. Retain real timings separately.

The 17 November lab verification recorded nine passing FillDB lifecycle scenarios and a measured 22-minute shutdown.
