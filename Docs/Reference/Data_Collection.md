# Data Collection

What each module reads, where the files come from in a BigFix deployment,
and how to lay them out so the Workbench finds them on its own.

## Folder Layout

Put everything for one deployment under one folder and point the Data
Folder at it. The Workbench looks in these subfolders:

```
<Data Folder>\
    Client_Loop\              Client Performance Counters export, Top 10 and UDP captures
    Client_Loop\Deployment_Information\   The deployment data that Collect Data for Client Performance Analysis collects with the loop capture
    Deployment_Information\   The Collect Deployment Information captures from the root server, when that task was run separately
    Perfmon\                  One or two PerfMon .blg captures
    FillDB_Performance\       FillDB performance .log files, or the analyzer CSV
```

The sample capture under `SampleData\BigFix Master Class 2026` follows this
layout and is a good reference for the file names. A file that lives
somewhere else, or under another name, can always be chosen by hand with
**Change** on step 2.

## Client Performance Analysis

Reviews how long clients take to evaluate their content, and why.

Under **Collection scope**, leave **All computers (no filter)** selected to include the whole deployment. To limit the collection, select a group under **Computer group (optional)**. Check the group name before you run the task.

Keep `collection-scope.json` with the files from the same Client_Loop folder. Save each run separately. For a group collection, check **Collection Scope** on the **Health Summary** worksheet before sharing results.

| Input | Required | Source |
|---|---|---|
| Client Performance Counters export | Yes | The analysis export from the BigFix console, or the XML written by `Utilities\query_properties.ps1`. Use the **Basic** export. The Advanced export carries extra columns and is not supported. |
| Report Start Date and End Date | Yes | The period the collection covers. |
| Top 10 slowest evaluations | No | The session relevance query in `Utilities\query_properties.ps1`, or its console export. Adds the Top 10 Most Expensive Evaluations table. |
| UDP notifications | No | The same script. Adds UDP coverage by relay and by subnet, and the Command Polling Review. |
| `Deployment_Information` folder | Yes | Collect Data for Client Performance Analysis writes it inside `Client_Loop`, and the module reads that copy first. Otherwise use the folder from the Collect Deployment Information task on the root server. The module reads `General_Info`, `Content_Info`, `Operator_Info`, `Action_Info` and `Client_Settings_Info` (the `.xml` capture is preferred and the `.log` is the fallback). Adds the Contributing Factors and Evaluation Frequency sections. Evaluation Frequency reads the active property intervals from `Property_Info`. |

**File names and input locations**

- **Client Performance Counters export**. `Client_Loop_*.xml`, `Client_Loop_*.csv`, `*Basic*`.
- **Report Start Date and End Date**. Entered on step 2.
- **Top 10 slowest evaluations**. `*top10-query-results*.csv`, `*top10*.csv`, `*top10*.txt`, `*top10*.xml`, and evaluation-time exports.
- **UDP notifications**. `*udp-notification*.csv`, `*udp_notification*.csv`, the `.xml` forms, `*udp-ping*.csv`, `*receiving*udp*.csv`.
- **`Deployment_Information` folder**. A folder named `Deployment_Information`.

## Perfmon Infrastructure Analysis

Scores Windows performance counters from a BigFix server against the
platform's requirements.

| Input | Required | Source |
|---|---|---|
| Capture 1 `.blg` file | Yes | A PerfMon data collector set on the root server or a relay, saved as a binary log. |
| Logical processors and physical disks | Detected | Override only when the detected value is wrong. |
| Physical memory (GB) | Yes | The server's RAM. A capture does not record it. |
| Virtual machine | Yes | Whether the server is a VM. |
| Capture 2 | No | A second server, or the same server after a change. Reported side by side. |
| Collection start and end | No | Defaults to the capture's own span. |

**File names and input locations**

- **Capture 1 `.blg` file**. `*.blg` under `Perfmon`.
- **Logical processors and physical disks**. Read from the capture.
- **Physical memory (GB)**. Entered on step 2.
- **Virtual machine**. Entered on step 2.
- **Capture 2**. A second `.blg`.
- **Collection start and end**. Entered on step 2.

Parsing a large capture can take several minutes. The Workbench converts the
binary log with `relog.exe`, which ships with Windows.

## FillDB Performance Analysis

Reviews how quickly FillDB processes client reports into the database.

| Input | Required | Source |
|---|---|---|
| FillDB performance log or CSV | Yes | The root server's FillDB performance logs, written when performance logging is enabled on the BES Root Server. Point the module at one log and it combines the rollover files beside it in order. An already analyzed CSV is accepted as well. |
| Collection start and end | No | Defaults to the log's own span. |

**File names and input locations**

- **FillDB performance log or CSV**. `*FillDB*` under `FillDB_Performance`, or `Logs\FillDB_Performance`.
- **Collection start and end**. Entered on step 2.

Raw logs are analyzed with `Utilities\MXFillDBPerf.exe`, which the module
runs for you.

## Collecting From A Deployment

The captures above come from three places:

1. **The BigFix console.** Export the Client Performance Counters analysis
   (Basic) to XML or CSV.
2. **The root server.** Run the PerfMon data collector set for the collection
   period and save the `.blg`. Enable FillDB performance logging for the same
   period and copy the logs. Run `Utilities\query_properties.ps1` for the Top
   10 and UDP captures.
3. **Confidential deployment data.** Captures include computer names, network
   details, operator information and configuration data. Treat them as
   confidential and review them before sharing.

Keep the captures for one deployment together. The Workbench never modifies
an input file.

## Master Class Lab Workflow

The live labs begin in the `Performance and Config Analysis` site in the BigFix console. Run the collection task first, then
retrieve the resulting capture and use it as the input for the matching module.
The sample data is for practicing the Workbench workflow; it does not replace
the collection task in a live lab.

When the site lists more than one version of a task or analysis, use the highest version shown in parentheses.

| Lab | BigFix collection task | Capture to retrieve | Workbench module |
|---|---|---|---|
| Client Performance | `BigFix Master Class -- Collect Data for Client Performance Analysis` | The `Client_Loop` folder. It holds `Client_Loop_*.xml`, the Top 10 and UDP captures and its own `Deployment_Information` folder | Client Performance Analysis |
| PerfMon | `BigFix Master Class -- Setup and Run PerfMon Counters` | The `.blg` file from each targeted server | PerfMon Infrastructure Analysis |
| FillDB (time permitting) | `BigFix Master Class -- Enable FillDB Performance Logging` | `FillDBPerf.log` and its rollover files after the restore | FillDB Performance Analysis |

For the Client Performance lab, confirm that the `BigFix Master Class
-- Client Performance Counters - Basic` analysis is active before running
the collection task. The collection task runs as a one-time action from the
root server. That one task collects everything Client Performance reads,
including the `Deployment_Information` folder the module requires.

For the PerfMon lab, run the task against the role servers in scope and
retrieve the logs directly from those machines. PerfMon logs are large and are
not uploaded by the lab tasks. For FillDB, verify the restore and retrieve the complete log set, including rollover files.

When a capture window is longer than the class session, the task run can be
demonstrated live and the instructor-provided sanitized capture can be used for
the analysis portion of the exercise.

## Service restarts

Before importing new tasks, finish existing captures with the original tasks.
Verify settings and stop older Disable actions that could affect new captures.

Enabling FillDB performance logging restarts FillDB. Check the scheduled
restore before leaving and compare the settings with their original values
afterward. FillDB may restart again. If no saved settings exist, check
`ServiceTransitions.log` for a warning and verify the outcome.
**POST HEALTH CHECK ONLY** applies default logging settings on request.
**Restore Custom** reapplies saved custom settings on request after the
capture ends. See [service restart and recovery guidance](Service_Restarts.md).

Check the Console status and exit code for each computer. **Failed** with
**-1** means a prompt was not confirmed. Review the service and restore
action before retrying. Results use the BigFix Client installation drive
with C: as the fallback for missing registration.
