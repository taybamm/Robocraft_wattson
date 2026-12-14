# Wattson daily report: 2026-09-08

SIMULATED: virtual PCs only. Energy values are simulated; the LLM's own energy is estimated from token counts.

## Energy

- No control: 19.81 kWh (simulated)
- With Wattson (PCs): 13.86 kWh (simulated)
- Wattson's own use: host 0.24 kWh (estimate), LLM 0.0285 kWh for 57,063 tokens (estimate)
- **Net saving: 5.68 kWh**

## Decisions

| Step | Count |
|---|---:|
| Planner proposed a power action (sleep/shutdown) | 154 |
| Policy allowed without approval | 154 |
| Policy: needs human approval at plan time | 0 |
| Policy blocked | 0 |
| Approval requests sent | 0 |
| Human approved / rejected / expired | 0 / 0 / 0 |
| Executed: sleep / shutdown / wake | 7 / 68 / 96 |

## End of day (16:00)

- Without Wattson the technician shuts down 61 PCs by hand.
- Wattson shut down 0; 17 are left for the technician (admin, protected, no verified Wake-on-LAN, or asleep).

## Per lab

| Lab | No control kWh | Wattson PCs kWh | Saving kWh | Executed | Not ready | Flagged |
|---|---:|---:|---:|---:|---:|---:|
| 7419 | 2.40 | 1.10 | 1.30 | 24 | 2 | 6 |
| 7420 | 3.17 | 1.87 | 1.29 | 28 | 6 | 4 |
| 7422 | 4.14 | 3.38 | 0.76 | 43 | 4 | 6 |
| 7424 | 1.73 | 0.31 | 1.42 | 9 | 0 | 3 |
| 7426 | 5.65 | 5.29 | 0.36 | 50 | 6 | 11 |
| 7428 | 2.72 | 1.91 | 0.81 | 17 | 3 | 4 |

## Alerts

- 08:00 7420-01 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7420-06 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7420-11 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7420-16 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7420-20 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7420-23 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7428-01 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7428-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7428-13 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7426-05 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7426-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7426-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7419-09 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7419-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7426-05 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7426-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7426-20 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 13:00 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 13:00 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7419-22 (morning_report_flag): status stale: no action taken
- 08:00 7426-14 (morning_report_flag): status stale: no action taken
- 08:15 7422-22 (morning_report_flag): status unknown: no action taken
- 08:15 7426-08 (morning_report_flag): status unknown: no action taken
- 08:45 7419-15 (morning_report_flag): status unknown: no action taken
- 08:45 7428-21 (morning_report_flag): status unknown: no action taken
- 09:00 7422-21 (morning_report_flag): status stale: no action taken
- 09:00 7426-16 (morning_report_flag): status stale: no action taken
- 09:15 7420-07 (morning_report_flag): status stale: no action taken
- 09:15 7426-04 (morning_report_flag): status unknown: no action taken
- 09:15 7428-06 (morning_report_flag): status stale: no action taken
- 09:45 7424-09 (morning_report_flag): status stale: no action taken
- 09:45 7426-10 (morning_report_flag): status stale: no action taken
- 10:15 7419-17 (morning_report_flag): status unknown: no action taken
- 10:15 7420-14 (morning_report_flag): status stale: no action taken
- 10:30 7424-20 (morning_report_flag): status stale: no action taken
- 11:30 7426-15 (morning_report_flag): status stale, unknown: no action taken
- 11:45 7422-24 (morning_report_flag): status unknown: no action taken
- 12:15 7419-ADMIN (morning_report_flag): status unknown: no action taken
- 12:45 7424-16 (morning_report_flag): status unknown: no action taken
- 13:45 7419-05 (morning_report_flag): status unknown: no action taken
- 13:45 7422-ADMIN (morning_report_flag): status stale: no action taken
- 14:00 7426-12 (morning_report_flag): status stale: no action taken
- 14:15 7420-25 (morning_report_flag): status stale: no action taken
- 14:15 7426-13 (morning_report_flag): status stale: no action taken
- 14:30 7422-13 (morning_report_flag): status stale: no action taken
- 14:30 7426-25 (morning_report_flag): status stale: no action taken
- 14:45 7419-20 (morning_report_flag): status unknown: no action taken
- 15:00 7420-16 (morning_report_flag): status unknown: no action taken
- 15:00 7426-05 (morning_report_flag): status unknown: no action taken
- 15:00 7428-ADMIN (morning_report_flag): status stale: no action taken
- 15:15 7428-25 (morning_report_flag): status unknown: no action taken
- 15:30 7426-21 (morning_report_flag): status stale: no action taken
- 15:45 7422-28 (morning_report_flag): status stale: no action taken
