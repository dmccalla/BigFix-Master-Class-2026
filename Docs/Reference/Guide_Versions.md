# Guide Versions

The published BigFix guide that the analysis thresholds are built against. When a new edition ships, check its values against this page, update the code and this page together, and record the change in the CHANGELOG.

Shared module thresholds and guide editions stay aligned across the three
products. Platform-only capacity figures and modules are documented in the
Platform copy. Published guidance and house values remain distinct.

## Guides in Use

| Guide | Document version | Published | Checked on | Used by |
|---|---|---|---|---|
| BigFix Non-Functional Requirements: A Checklist Approach | 11.x.4 | 06-08-2026 | 10-19-2026 | PerfMon, FillDB |

The BigFix Capacity Planning guide applies to the Platform Health Check.

## NFR Guide Values

| Check | NFR item | Page | Guide value | Code value |
|---|---|---|---|---|
| Storage queue depth | PRF-INF-01 | 14 | 1 or less per physical device | Same |
| Storage latency | PRF-INF-02 | 14 | 1 ms or less per physical device | Same |
| Storage operations | PRF-INF-03 | 14 | No flat-lining under load. 5,000 transfers per second for database storage | Not scored, by ruling 12-17-2026. Shown for context. The 5,000 transfers per second describes what the storage should support. Under-load flat-lining requires consultant review. |
| CPU utilization | PRF-INF-04 | 15 | 80% or less. 50% to 80% on a virtual machine | Same |
| CPU queue length | PRF-INF-05 | 15 | 4 or less | Same |
| CPU privileged time | PRF-INF-06 | 15 | 10% or less of aggregate CPU | 10% of total CPU time, by ruling 10-19-2026 |
| Network health | PRF-INF-07 | 16 | Error and discard counters approach zero | Any increase between readings is Advisory. The area fails when more than 5% of readings show an increase, by ruling 12-17-2026. The 5% is a house value |
| Memory health | PRF-INF-09 | 17 | Paging File % Usage Peak 5% or less of physical memory | Same. The counter is converted from a share of the page file. It holds the peak since the last restart, so the area is judged on that peak. Page file % Usage during the capture is context only, by ruling 12-10-2026 |
| FillDB health check | PRF-BIG-30 | 25 | Parallel DB Update (Short Batch), Parallel DB Update, Batch Rate and Parallel Parsing rate Good or Great | Scored on these four only. Good or Great earns 100, Poor earns 0, by ruling 10-19-2026 |

### How PerfMon Judges A Counter

Ruling 12-17-2026. This replaces the capture average rule of 07-02-2026.
Each averaged counter is read two ways: its average across the capture and
its average in its busiest hour.

| Busiest hour | Capture average | Status |
|---|---|---|
| Within the limit | Within the limit | Pass |
| Over the limit | Within the limit | Advisory |
| Over the limit | Over the limit | Fail |

- The busiest hour is the 60-minute window with the highest average. Only
  full windows count.
- A capture of one hour or less is judged as one period on its average.
- A virtual machine is also Advisory when its busiest hour is under 50% CPU.
- Memory Health is judged on the page file peak since the last restart.
- Storage Operations is not scored. The score covers the other seven areas.
- Each area takes the status of its worst counter.

The PerfMon workbook lists the same rules on its "How Results Are Judged"
sheet. `Tests/test_perfmon_two_number_rule.py` holds the rule and the wording.

PerfMon applies only the guide's limits. The warning levels it once used (CPU utilization 70%, CPU queue 3, privileged time 8%, page file 4%) are not in the guide and were removed by ruling 10-19-2026.

## Values With No Published Source

These are house values. Neither guide states them.

| Value | Where |
|---|---|
| Client loop groups at 15, 30 and 60 minutes | Client Performance |
| Score cut-offs 90 and 70 | Client Performance, PerfMon, FillDB |
| Busiest-hour window of 60 minutes, by ruling 12-17-2026 | PerfMon |
| Network Health fails when more than 5% of readings show an increase, by ruling 12-17-2026 | PerfMon |
| ActionSite 10 MB soft warning (Needs Attention) and 25 MB hard ceiling (Critical), by ruling 10-19-2026 | Client Performance, Contributing Factors |
| Subscribed sites 100, computer groups 100, Fixlets and tasks 80,000 | Client Performance, Contributing Factors |
| Analyses or properties 10,000 total or 500 active | Client Performance, Contributing Factors |
| Master operators 5, master operator open actions 25, master operator content 50 | Client Performance, Contributing Factors |
| Analysis properties every 6 hours or longer | Client Performance, Evaluation Frequency |
| Severe loops over 120 minutes | Client Performance |
| FastHashVerify 20 ms work and 60 ms sleep | Client Performance, Client Settings |
| Command polling interval plus 600 seconds | Client Performance, Notification and Polling |
