# Changelog

Release summaries for Master Class Diagnostics Workbench. See [release notes](Docs/Releases/README.md)
for downloads and setup, or [commit history](https://github.com/dmccalla/BigFix-Master-Class-2026/commits/main/) for implementation details.

## [Unreleased]

- Code comments in every task, analysis and helper script were checked
  against the code and corrected. Pauses, defaults, task names and the
  restore behavior are described as the code now works.

- FillDB Performance logging: an older cleanup action can no longer act on
  a later capture. Each enable writes its own action ID to
  `__FillDB_Perf_Logs_Capture_ID` and the cleanup action it creates requires
  that ID. Before this, a second enable within a day could restart FillDB
  twice and leave saved-value markers behind. Found in the lab.

- Service restarts: a stop or start request now has 30 seconds to show as
  pending before the task treats it as a failure.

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
  Health Check, for example `__FillDB_Perf_Logs_Path_Original`. Logging
  enabled with an earlier version of the task is ended with the WARNING
  fixlet.
- The enable task now fails when the Root Server could not create its
  scheduled cleanup action. Before, the action reported Completed with
  logging on and no cleanup scheduled. End the logging with the WARNING
  fixlet.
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
