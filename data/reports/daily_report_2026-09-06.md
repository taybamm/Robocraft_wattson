# Wattson daily report: 2026-09-06

SIMULATED: virtual PCs only. Energy values are simulated; the LLM's own energy is estimated from token counts.

## Energy

- No control: 17.37 kWh (simulated)
- With Wattson (PCs): 9.49 kWh (simulated)
- Wattson's own use: host 0.24 kWh (estimate), LLM 0.0277 kWh for 55,362 tokens (estimate)
- **Net saving: 7.61 kWh**

## Decisions

| Step | Count |
|---|---:|
| Planner proposed a power action (sleep/shutdown) | 154 |
| Policy allowed without approval | 154 |
| Policy: needs human approval at plan time | 0 |
| Policy blocked | 0 |
| Approval requests sent | 0 |
| Human approved / rejected / expired | 0 / 0 / 0 |
| Executed: sleep / shutdown / wake | 7 / 62 / 49 |

## End of day (16:00)

- Without Wattson the technician shuts down 67 PCs by hand.
- Wattson shut down 0; 19 are left for the technician (admin, protected, no verified Wake-on-LAN, or asleep).

## Per lab

| Lab | No control kWh | Wattson PCs kWh | Saving kWh | Executed | Not ready | Flagged |
|---|---:|---:|---:|---:|---:|---:|
| 7419 | 1.42 | 0.32 | 1.10 | 7 | 0 | 2 |
| 7420 | 2.41 | 0.35 | 2.06 | 13 | 0 | 3 |
| 7422 | 2.07 | 0.32 | 1.75 | 11 | 0 | 4 |
| 7424 | 5.52 | 4.67 | 0.85 | 39 | 1 | 4 |
| 7426 | 2.64 | 1.22 | 1.41 | 21 | 2 | 3 |
| 7428 | 3.31 | 2.60 | 0.70 | 27 | 2 | 6 |

## Alerts

- 10:00 7426-05 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:00 7426-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7424-16 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 12:30 7428-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 12:30 7428-13 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7428-25 (morning_report_flag): status unknown: no action taken
- 08:30 7422-04 (morning_report_flag): status unknown: no action taken
- 09:00 7428-11 (morning_report_flag): status unknown: no action taken
- 09:30 7428-19 (morning_report_flag): status stale: no action taken
- 09:45 7428-04 (morning_report_flag): status unknown: no action taken
- 09:45 7428-06 (morning_report_flag): status stale: no action taken
- 10:00 7422-12 (morning_report_flag): status unknown: no action taken
- 10:15 7426-ADMIN (morning_report_flag): status unknown: no action taken
- 11:00 7419-ADMIN (morning_report_flag): status stale: no action taken
- 11:15 7419-06 (morning_report_flag): status unknown: no action taken
- 12:00 7426-12 (morning_report_flag): status stale: no action taken
- 12:00 7426-18 (morning_report_flag): status unknown: no action taken
- 12:00 7428-01 (morning_report_flag): status unknown: no action taken
- 12:45 7420-17 (morning_report_flag): status stale: no action taken
- 12:45 7424-20 (morning_report_flag): status unknown: no action taken
- 13:00 7422-06 (morning_report_flag): status unknown: no action taken
- 13:15 7420-19 (morning_report_flag): status unknown: no action taken
- 13:15 7424-08 (morning_report_flag): status stale: no action taken
- 14:15 7422-01 (morning_report_flag): status unknown: no action taken
- 14:45 7424-10 (morning_report_flag): status stale, unknown: no action taken
- 15:00 7424-07 (morning_report_flag): status unknown: no action taken
- 15:30 7420-16 (morning_report_flag): status unknown: no action taken
