# Changelog

Release summaries for Master Class Diagnostics Workbench. See [release notes](Docs/Releases/README.md)
for downloads and setup, or [commit history](https://github.com/dmccalla/BigFix-Master-Class-2026/commits/main/) for implementation details.

## [Unreleased]

- Read the collection scope from Windows PowerShell output even when the file starts with a UTF-8 byte order mark.
- Clarify how logging settings are restored in the guides.
- Clarify when to set a logging duration and when to leave logging on for troubleshooting.
- Restore the logging settings saved at the start of each capture. If no settings were saved, log a warning before applying the default logging settings for that service.

- Keep the informational note in Client Performance Mini Reports without a findings heading or an empty assessment.
- Document Client Performance group selection, Mini Report results and the UDP filter.
- Reframe the Client Performance mini report as informational. It reports observed values and per-row status labels and raises no findings. Findings live in the full Master Class Diagnostics Workbench report.
- Move the mini-report informational note into the Findings raised section of the infographic so the graphic fits on the first page.
- Restructure the Top 10 Most Expensive Evaluations section with a short lead before the table and one follow-up idea per paragraph after it.
- Sign in to the IEM CLI immediately before the deployment queries in Client Performance so long captures do not leave the session idle.
- Check the copy to Backup before a task removes earlier results. A failed
  copy now ends the action as Failed with exit code 118. The task removes
  nothing after it. The copy was not checked before, so a failed copy still
  led to the removal. Each affected task form has a row for 118.
  The copy uses `/I`, so xcopy never waits for an answer when the Backup
  folder is missing.
- Rename the task Setup and Run Perfmon Counters to Setup and Run PerfMon
  Counters. The file name and the Console title change. Task forms that
  look for an open PerfMon action find it under either spelling. Capture
  paths are unchanged: `Results\Perfmon`, `Scripts\Perfmon` and the
  `Perfmon_` file prefix. The User Guide and the Lab Guide use the new name.
- Name the PerfMon setup logs in the Setup and Run PerfMon Counters form,
  for an action that fails at `perfmonSetup.bat`.
- Rewrite the Lab Guide collection exercise for Collect Data for Client
  Performance Analysis. One section replaces the Deployment Information
  section and the counter task section. The form picture shows the new
  task. Version suffixes are out of the task and analysis names in the
  exercise text.
- Read one active copy of the Client Performance Counters analysis in both
  collection tasks, the one with the highest ID. A second copy of the
  analysis made each property report a duplicate note in place of a value.
  The duplicate note no longer holds commas, which shifted the columns.
  The task form already said this. The Health Check tasks already did it.
- Note in AGENTS.md that the lab Repository Site is on hold. Lab content is
  put into the lab sites directly until it is configured.
- Add Collect Data for Client Performance Analysis. One task collects the
  Client Loop data and the deployment data the module reads. It writes to
  `Results\Client_Loop`, with the deployment data in
  `Client_Loop\Deployment_Information`. It backs up the earlier run and
  replaces it. The Workbench reads that copy for the module. The two
  separate tasks still work.
- Name Collect Data for Client Performance Analysis in the User Guide as
  the one task for the module. The two separate tasks stay as the other
  way to collect. The Lab Guide notes the new task. Its exercise still
  uses the two separate tasks.
- Hold every collection task to the shared root and Results folders with a
  test. A Health Check task was found writing to a folder of its own, where
  the application did not look. No task here had the fault.
- Report the Root Server BufferDir size in KB in Collect Deployment
  Information. "Buffer Dir Size" repeated the file count.
- The request helper in Collect Deployment Information now matches the main
  Workbench copy. Init accepts an optional request count and query list hash
  for a task that sends part of the query list. Collect Deployment
  Information passes neither. Its run record does not change.
- PerfMon setup now stop and report the Windows error
  if creating or starting the BFPerf counter set fails.
- Detect the PerfMon capture window when Windows displays dates in
  day-month-year order. Use one date order for both timestamps.
- Collect Deployment Information now uses the same 189 requests as Health
  Check. The four additional Client Settings queries identify computers for
  relay diagnostics, authentication, reporting interval and download cache
  checks. The diagnostics password value is never returned.

- Updated the Console descriptions for all collection and configuration
  content. Forms use the shared layout, show task-specific release notes
  and collect XML without prompting for optional readable logs.

- Small FillDB captures can still produce a report when the analyzer cannot
  calculate its run statistics. Missing capture times come from the raw logs.
  Empty logs and logs with no measured activity are rejected.

- Removed dated review references and personal attributions from technical comments.

- Restored the FillDB performance logging overhead and duration guidance.
  Removed duplicate confirmation advice from troubleshooting.

- Classified service restarts as required, possible or unnecessary on task forms.
  The summaries distinguish service restarts from server reboots.

- Updated the exit code tables on 5 task forms. Each entry explains what
  happened and what to check before repeating the affected step.

- Assigned shared results to collection and service failures. Partial
  collections retain their output and return 108. The Workbench distinguishes
  permission, file and timeout failures from unclassified child results.

- Fixed Collect Deployment Information reporting Fixed when an API
  helper failed. The action now fails with the helper exit code.

- Updated collection tasks and analyses to 2.5. Import the matching analyses
  with the tasks. Collectors look up the analyses by their full titles.
  The source release date is December 28, 2026.

- Updated the FillDB performance logging task descriptions.
  The header shows the target, API credential requirements and service restart conditions.
  The forms explain where to find the logs and when to restore custom settings.

- Updated the Workbench User Guide, Lab Guide and collection references for FillDB resets, recovery and the Client drive.

- Results now go to the same drive the BigFix Client is installed on. The driveLetter
  parameter sets that drive in every task. It falls back to C: when
  BESClient.exe is not found. A consultant can still change it. An override
  must be made in every task.
  - Setup and Run PerfMon Counters now falls back to C: when BESClient.exe is
    not found. Before, that case failed the action.

- Collect Deployment Information now labels two answers by what their
  queries count. The queries are unchanged.
  - DI-055 now reads "Number of relays that have not reported within the
    last 7 days". It used the 1-day label of DI-054.
  - DI-114 now reads "Number of Operators Logged In Within Four Weeks". It
    read "Not Logged for One Month".

- FillDB performance logging now follows the reset design of 12-22-2026.
  It replaces the restore design of 12-21-2026. A lab run on 12-21-2026
  found that a second WARNING could turn off a server's own logging.
  - The Enable saves the logging settings it finds and opens a capture. A
    repeated Enable in the same capture keeps the saved copy. A new capture
    replaces the saved copy only when the current settings differ from
    factory defaults.
  - The scheduled reset and the POST HEALTH CHECK ONLY task share one reset.
    It returns logging to factory defaults: EnablePerformanceLogging as a
    DWORD of 1, an empty PerformanceDataPath and a 100 MB
    PerfLogFileSizeLimit. It closes the capture and keeps the saved copy. It
    restarts FillDB only if a logging setting must change or an earlier
    reset did not finish its restart.
  - The POST HEALTH CHECK ONLY task can run during a capture. It ends the
    capture, so the scheduled reset makes no further change.
  - A reset that wrote the settings but did not finish its restart leaves
    the capture open. The next reset completes and verifies the restart
    before it closes the capture.
  - The reset writes a Reset_Record client setting with the time, the
    capture it closed and the settings that were custom.
  - The WARNING fixlet is renamed "Restore Custom FillDB Performance Logging
    Settings". It writes the saved custom settings back. It is relevant only
    when the saved settings were custom, no capture is open and a restore
    would change the current settings. Run it only at the customer's
    request.
  - The POST HEALTH CHECK ONLY task is renamed "Reset FillDB Performance
    Logging to Factory Defaults". The file name is unchanged.
  - The scheduled reset title says "MAY RESTART BES FILLDB SERVICE".
  - Enable FillDB Performance Logging is relevant again after a reset.
    Before, the factory values hid it, so a second collection could not
    start. An empty or missing PerformanceDataPath now counts as logging not
    set.
  - Task descriptions, prompts, notices and READMEs say reset to factory
    defaults or restore custom settings, as each task does.

- The FillDB performance logging tasks now accept only Y or y at the restart
  prompt. Any other answer stops the action before anything changes. The
  Console shows the action as Failed with exit code -1, "Operator
  confirmation not received". This covers N, a blank answer and an
  unexpected answer such as "yes".
  - Before, the Enable and Restore Custom tasks reported success when the
    answer was neither Y nor N. The POST HEALTH CHECK ONLY task reported
    success even after N. None of them made the change.

- The FillDB performance logging tasks now save each registry value's type
  with its value. Restore Custom writes the value back with that type, REG_SZ or REG_DWORD. Before, a fixed type
  was written, so a value could come back with a different type.
  - A repeated enable keeps the first saved value and type.
  - The enable stops before any change, with exit code 24015, when a value
    it manages has another registry type.
  - Restore Custom stops before any change, with exit code 24016, when a
    saved value has no saved type. The type is not guessed.
  - The Enable FillDB Performance Logging task writes
    EnablePerformanceLogging as a DWORD. Before, it wrote the string 1.

- Upgrading from an earlier release now has a required order.
  Complete all captures started with the previous collection tasks before
  importing this update. Verify that their logging settings have been
  restored and that their scheduled cleanup actions can no longer change
  those settings.
  1. Complete the earlier captures and verify their logging settings.
  2. Identify and stop any remaining older Disable actions that could affect
     those computers.
  3. Then import the new tasks and start new captures.
  - Affected releases: v2.0, v2.1 and v2.2. They saved the FillDB performance
    settings under another name.

- The FillDB performance Enable and POST HEALTH CHECK ONLY tasks check for
  an earlier capture before changing logging settings or stopping the
  affected service. They stop with exit code 24017 when the earlier saved
  records remain, no newer capture has started for that service, and the
  earlier release's checks show logging still on. The log names the
  records, which remain unchanged.
  - The check does not find every unfinished capture. Logging that was
    turned off does not prove the settings were restored.
  - The check cannot see an earlier Disable action that is still open.
    The upgrade steps apply even when 24017 does not appear.

- Code comments in every task, analysis and helper script were checked
  against the code and corrected. Pauses, defaults, task names and the
  restore behavior are described as the code now works.

- FillDB Performance logging: an older cleanup action can no longer act on
  a later capture. Each enable writes its own action ID to
  `__FillDB_Perf_Logs_Capture_ID` and the cleanup action it creates requires
  that ID. Before this, a second enable within a day could restart FillDB
  twice and leave saved-value markers behind. Found in the lab.

- FillDB restarts: the FillDB Performance tasks now wait up to 60 minutes for
  FillDB to stop and up to 60 minutes for it to start. A start request that
  leaves FillDB stopped for 30 seconds is made once more. FillDB counts as
  started once the same process has run for 10 seconds. A retry never resets
  the limit, and the task never kills the service. The limits are Health
  Check policy, not values from the product documentation.

- Enable FillDB Performance Logging now waits up to 15 minutes for the Root
  Server API to answer before it logs in. The login and the post each have 5
  minutes. A login or post still running at the limit is ended.

- A failed restart, login or post now ends the action as Failed with its own
  exit code: 24010 (service not seen stopped), 24011 (service not seen
  running), 24012 (Windows error or service not found), 24001 (login), 24013
  (Root Server API did not answer) and 24014 (creation of the cleanup action
  could not be confirmed). Each failure is written to
  C:\ProgramData\MasterClassWorkbench\ServiceTransitions.log on the server, with the
  elapsed time and the last service state seen. Passwords are never written
  there.

- The FillDB Performance WARNING fixlet writes its closing note under C:,
  where the enable task keeps the logs. It used the server install drive,
  so on a server installed elsewhere the action reported exit code 1.

- FillDB Performance logging cleanup: the saved-value marker removals are now
  dated with the current time. That covers the generated cleanup action, the
  WARNING fixlet and the POST HEALTH CHECK ONLY fixlet. A cleanup action
  issued before the enable it ended up cleaning used its own issue date.
  BigFix ignores a setting change older than the setting, so the markers
  stayed behind. Found in the Health Check lab.

- FillDB Performance logging cleanup now returns every setting to its state
  before the collection. The enable task saves each value it changes, once.
  Cleanup restores each saved value and removes a value that did not exist
  before. The saved settings use the same names as the BigFix Platform
  Health Check, for example `__FillDB_Perf_Logs_Path_Original`. Some
  earlier versions saved logging settings under different names. Complete
  any capture started with an earlier version using the same task versions
  that started it before importing this update. Follow the upgrade steps
  above.
- The enable task now fails when the Root Server could not create its
  scheduled cleanup action. Before, the action reported Completed with
  logging on and no cleanup scheduled. End the logging with the WARNING
  fixlet.
- Use the measured FillDB capture times when available. Explain the triangle
  markers on PerfMon charts that cap tall spikes. Sync the shared sample
  validation record with the Platform Health Check.
- Judge each PerfMon counter on two numbers: its average across the capture
  and its average in its busiest hour. An area is Advisory when only the
  busiest hour is over the limit. It fails when the capture average is over
  the limit too. A result no longer depends on how long the capture ran.
- Report an isolated packet error or discard as Advisory in Network Health.
  The area fails when more than 5% of readings show an increase.
- Show Storage Operations for context and leave it out of the PerfMon score.
  The score covers the other seven areas.
- Add a "How Results Are Judged" sheet to the PerfMon workbook.
- Name PerfMon counters as PerfMon names them. Give each figure its own line
  and unit in the Assessment by Area table.
- Count PerfMon areas the same way in the Capture Summary and the scorecard.
- List each PerfMon recommended action as its own short line.
- Ask for the physical RAM, not a new capture, when Memory Health cannot be
  verified only because RAM is missing.
- Remove the confidence sentence from PerfMon observations. Remove the
  Confidence column from the PerfMon workbook.
- Shorten the Network Health and Memory Health limit text in the PerfMon
  Assessment by Area table.

- Format PerfMon and Client Loop Mini Report findings with distinct status,
  evidence, and recommended action paragraphs.
- Update the development lock from filelock 4.2.9 to 4.3.3. This resolves
  the 30 filelock CVEs reported by Dependabot.
  CVE-2026-144333, CVE-2026-144334, CVE-2026-144335, CVE-2026-144336, CVE-2026-144338,
  CVE-2026-144339, CVE-2026-144340, CVE-2026-144342, CVE-2026-144349, CVE-2026-144350,
  CVE-2026-144351, CVE-2026-144352, CVE-2026-144353, CVE-2026-144381, CVE-2026-144382,
  CVE-2026-144383, CVE-2026-144384, CVE-2026-144385, CVE-2026-144386, CVE-2026-144387,
  CVE-2026-144388, CVE-2026-144389, CVE-2026-144391, CVE-2026-144392, CVE-2026-144393,
  CVE-2026-144394, CVE-2026-144395, CVE-2026-144403, CVE-2026-144404, CVE-2026-144405.
- Populate Physical Memory for each PerfMon BLG when its raw counters give a
  consistent RAM estimate.
- Show the source server name in each PerfMon capture heading.
- Add counter-specific recommended actions to each PerfMon Mini Report capture.

- Lab Guide: the PerfMon table names both disk queue counters for
  PRF-INF-01. The CPU and memory standards no longer say aggregate.
- Report accuracy fixes shared with the main Workbench:
  - PerfMon Memory Health is judged on the page file peak since the last
    restart, and the capture range is shown beside it. The Mini Report,
    scorecard and workbook no longer give an average, a count of readings
    over the limit or a breach window for this counter.
  - Client UDP notes name devices that are missing from the UDP capture. The
    run log warns when the two UDP captures disagree.
- Second round of report accuracy fixes shared with the main Workbench:
  - PerfMon:
    - Peaks are rounded once, so CPU Privileged Time reads 32.9.
    - CPU Latency drops the confidence note, because its limit is fixed.
    - Limits read "X or less" in Assessment by Area and the Memory Health
      row.
    - Counter charts mark every reading above the top of the chart.
    - Network Health charts anchor under either chart heading.
  - Storage Queue Depth is judged on Current and Avg. Disk Queue Length.
  - FillDB states the guide check coverage once.
  - Client:
    - Subnets sort by network.
    - Relay names print as captured.
    - The Top 10 states how it is ranked, and the /24 subnet mask is stated.
    - Retrieved properties count only the ones that are not reserved.
    - The analyses count says "active".
  - Collect Deployment Information:
    - The external site count leaves out ActionSite, and the table lists
      every external site.
    - Two task labels read right: Activated and More Than Two Computers.
    - The new DI-185 query collects the download cache limit with a Default
      count.
  - The shared demo matches main. The sample UDP capture now includes the
    137 root-attached Clients, and the SQL folder holds no login or query
    text columns.
- Name document files `Product_Document_Version`. The User Guide is now
  `Master_Class_Workbench_User_Guide_2.2` and the Lab Guide is
  `Master_Class_Lab_Guide_2.2`. The release package and the guide check find
  the User Guide by pattern, so a new version needs only a rename.
- Allow PowerShell scripts for the processes the tests start. A plain test run
  now works where Windows blocks scripts by default.
- Add the SQL task commit reference to the shared demo manifest, so the demo
  data matches the main repository again.
- Run the real build tests by default. `Tests/conftest.py` turns on
  `WORKBENCH_RUN_E2E` and `WORKBENCH_RUN_DELIVERY`. Set either to `0` for a
  quick run. Update the delivery test to expect the "Critical" score label.
- Run the task form JavaScript tests in Edge through Playwright. They no
  longer need Node, so they no longer skip when it is missing.
- Correct the User Guide reference to section 1.3 so it matches the heading.
- Add a guide check, `Build/check_guides.py`, with tests. It fails on a named
  cross-reference that does not match its heading, a link to Markdown, a
  wrong contents page number, body text too close to the footer, or a page
  under one third full. Add the guide rules to `AGENTS.md`.
- Keep Windows launcher setup and recovery instructions together in the
  User Guide and place the full build benchmark with its heading. Put the
  guide first in the documentation index and simplify the input tables.
- Omit version suffixes from task and analysis names in the User Guide and
  the data collection reference. Say which version to use when the site lists
  more than one. Align the Document Control date format and clarify the large
  PerfMon sample instructions.
- Show **Needs Attention** for Client Loop scores of 70 to 89 in the infographic,
  workbook, and run log.
- Add a What to collect table to the Client Performance, Perfmon and FillDB sections of the User Guide. Each table names the task to run for that module.

- Restore the heading bookmarks in the User Guide PDF.

- Correct the User Guide setup wording. The launcher installs the required packages on the first launch, and it can create the private environment because uv is installed. Keep the Install uv section about uv.

- Correct the User Guide collection guidance and move it ahead of setup as section 1.3. Remove the Perfmon collector cleanup step, describe the FillDB action that disables logging automatically, and say where the Perfmon files go. Explain uv, the application folder, internet access during setup, and how the reports open in LibreOffice. Add a Results folder figure and recapture the screenshots with Customer_Name as the run name.

- Remove documentation links to records that are no longer in the repository.

- Document GitHub Repository Sites as the rebuilt lab's content sync path.

- Correct the 90-day action age label in deployment collection. Update the
  deployment query contract hash to match.

- Put the uv-first Installation Checklist after Document Control and the table of contents in the User Guide. Use uv in the Windows launcher when available and include uv.lock in release ZIPs.

- Use Client instead of Agent in the Client Performance guidance text.

- Show advisory PerfMon counter values in amber on the scorecard.

- Use the dedicated UDP capture for Client Loop UDP diagnostics. Calculate combined UDP and polling checks from devices with both results and leave missing observations blank.

- Show the longest single recorded evaluation in the Client Loop infographic and its key, including timing results outside the report table preview.

- Correct a one-second loss when converting Client Loop durations from decimal minutes.

- Refresh service restart planning, failure recovery and cleanup guidance in the current guides and lab scenarios. Verify the revised Word PDFs, live FillDB lifecycles and an actual 22-minute service shutdown.

- Wait for actual Windows service transitions in FillDB logging and cleanup tasks. Record progress, attempt recovery after stop errors, and preserve failure status. Correct restart guidance and add native PowerShell long-transition tests.

- Refresh locked runtime and developer dependencies with the seven-day cooldown for the 13 November weekly code sweep. Correct the deployment helper comment so the product naming check passes.

- Use Findings in Client Performance and PerfMon Mini Reports. Present findings and supporting evidence in the consultant's assessment voice.

- Collect the Web Reports, WebUI, Plugin Portal, and BigFix Explorer versions for every host that reports one, so deployment findings can judge component versions against the root server.

- Explain the Collect Deployment Information task with comments only: why its PowerShell helper exists, what it does and does not do, and what each query asks. No query or behavior changed.

- Update the development dependency PyYAML to 6.0.5 under the seven-day cooldown. It limits the input behind CVE-2026-142207.

- Remove another project's brand font from the task form headings. They use Segoe UI, as they did before 12-26.

- Check how the FillDB service is managed before Enable FillDB Performance Logging, its automatic reset or its POST HEALTH CHECK ONLY task changes it. A FillDB that a Windows failover cluster manages is left alone and the task ends as Failed with exit code 119. When the check cannot confirm that a change is safe, the code is 120. A FillDB that was already stopped is never started, and the code is 121. Each check writes a line to `%ProgramData%\MasterClassWorkbench\ServiceTransitions.log`.
- Run the PerfMon setup test batch by its full path. The test named the
  file alone, so it failed in a shell that sets
  NoDefaultCurrentDirectoryInExePath. It now runs with that setting on and
  off, and from folders whose names hold spaces and symbols. Test only.
- Remove the task Collect Client Performance Counter Analysis Data. Collect
  Data for Client Performance Analysis collects the same results and the
  deployment data the module reads. Both tasks wrote to
  `Results\Client_Loop`, and each cleared what the other had collected.
  The User Guide, the Lab Guide, the Data Collection reference
  page and the Client Performance Counters - Basic analysis form no
  longer name the removed task.
- Correct spelling and grammar in the task comments. No action script,
  relevance or form text changed.

## [2.2] - 2026-11-02

- Expand Client Performance property evaluation and client-setting context. Name the delivered Excel worksheet when a report preview is shortened and retain the complete dataset.
- Standardize health score bands and apply the approved PerfMon and FillDB assessment criteria. Preserve analyzer measurements and explain missing or unassessed evidence.
- Improve deployment collection diagnostics, pacing, partial-capture handling, and automatic logging cleanup.
- Correct Mini Report explanations, charts, tables, and pagination. Stop runs when required output is missing or a module fails.
- Strengthen credential handling, input limits, workbook text handling, and local data processing.
- Include the shared practice dataset with 2,537 clients and a separate large PerfMon download with neutral identifiers.
- Update the Word/PDF user and lab guides, delivery instructions, and Windows launcher setup.

## [2.1] - 2026-10-15

- Add dark mode and publish the student User Guide in Word and PDF.
- Improve evaluation-name resolution, analysis matching, and support for partial Client Performance captures.
- Correct Client Loop score bands, minimum-interval reporting, and collector consistency.
- Reject reversed date ranges and document how to unblock downloaded Windows launchers.

## [2.0]

- Introduce Client Performance, PerfMon, and FillDB modules with Mini Reports, infographics, and Excel workbooks.
- Provide the desktop workflow, Windows launcher, practice dataset, and collection guides.
- Keep complete relay and subnet data in workbooks while showing concise report previews.
- Correct collection queries, FillDB assessment explanations, and failed-output handling.
- Support legacy Excel inputs and distribute release packages with an SBOM and checksums.

[Unreleased]: https://github.com/dmccalla/BigFix-Master-Class-2026/compare/v2.2...HEAD
[2.2]: https://github.com/dmccalla/BigFix-Master-Class-2026/releases/tag/v2.2
[2.1]: https://github.com/dmccalla/BigFix-Master-Class-2026/releases/tag/v2.1
[2.0]: https://github.com/dmccalla/BigFix-Master-Class-2026/releases/tag/v2.0
