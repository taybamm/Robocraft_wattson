# Wattson daily report: 2026-09-07

SIMULATED: virtual PCs only. Energy values are simulated; the LLM's own energy is estimated from token counts.

## Energy

- No control: 25.50 kWh (simulated)
- With Wattson (PCs): 20.99 kWh (simulated)
- Wattson's own use: host 0.24 kWh (estimate), LLM 0.0295 kWh for 58,904 tokens (estimate)
- **Net saving: 4.24 kWh**

## Decisions

| Step | Count |
|---|---:|
| Planner proposed a power action (sleep/shutdown) | 154 |
| Policy allowed without approval | 154 |
| Policy: needs human approval at plan time | 0 |
| Policy blocked | 0 |
| Approval requests sent | 0 |
| Human approved / rejected / expired | 0 / 0 / 0 |
| Executed: sleep / shutdown / wake | 10 / 78 / 185 |

## End of day (16:00)

- Without Wattson the technician shuts down 55 PCs by hand.
- Wattson shut down 0; 17 are left for the technician (admin, protected, no verified Wake-on-LAN, or asleep).

## Per lab

| Lab | No control kWh | Wattson PCs kWh | Saving kWh | Executed | Not ready | Flagged |
|---|---:|---:|---:|---:|---:|---:|
| 7419 | 5.01 | 4.60 | 0.41 | 51 | 8 | 6 |
| 7420 | 5.46 | 4.82 | 0.64 | 53 | 10 | 4 |
| 7422 | 4.46 | 2.90 | 1.56 | 37 | 2 | 3 |
| 7424 | 4.63 | 4.09 | 0.53 | 52 | 1 | 5 |
| 7426 | 2.16 | 1.35 | 0.81 | 24 | 2 | 4 |
| 7428 | 3.78 | 3.23 | 0.56 | 56 | 3 | 7 |

## Alerts

- 08:00 7419-01 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7419-06 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7419-09 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7419-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7419-14 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7420-06 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7420-11 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7420-16 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7420-20 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:30 7420-23 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7426-05 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7426-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7428-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:30 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:30 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7420-06 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7420-11 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7420-16 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7420-20 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7420-23 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7424-26 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7419-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7419-14 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7419-24 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 13:00 7428-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 13:00 7428-09 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:00 7428-09 (morning_report_flag): status stale: no action taken
- 08:15 7424-10 (morning_report_flag): status unknown: no action taken
- 09:00 7426-09 (morning_report_flag): status stale: no action taken
- 09:00 7428-06 (morning_report_flag): status unknown: no action taken
- 09:15 7420-05 (morning_report_flag): status unknown: no action taken
- 09:15 7420-19 (morning_report_flag): status unknown: no action taken
- 09:30 7422-26 (morning_report_flag): status stale: no action taken
- 10:00 7424-ADMIN (morning_report_flag): status conflicting: no action taken
- 10:00 7426-15 (morning_report_flag): status unknown: no action taken
- 10:15 7428-16 (morning_report_flag): status stale: no action taken
- 10:15 7428-24 (morning_report_flag): status stale: no action taken
- 10:30 7419-10 (morning_report_flag): status unknown: no action taken
- 10:30 7426-ADMIN (morning_report_flag): status stale: no action taken
- 10:45 7426-13 (morning_report_flag): status unknown: no action taken
- 10:45 7428-14 (morning_report_flag): status unknown: no action taken
- 11:00 7428-03 (morning_report_flag): status stale: no action taken
- 11:15 7419-01 (morning_report_flag): status stale: no action taken
- 11:15 7420-13 (morning_report_flag): status unknown: no action taken
- 11:30 7428-01 (morning_report_flag): status stale: no action taken
- 11:45 7419-12 (morning_report_flag): status stale: no action taken
- 11:45 7419-14 (morning_report_flag): status unknown: no action taken
- 11:45 7419-19 (morning_report_flag): status stale: no action taken
- 12:00 7422-18 (morning_report_flag): status stale: no action taken
- 12:15 7420-24 (morning_report_flag): status unknown: no action taken
- 14:00 7424-05 (morning_report_flag): status stale: no action taken
- 14:15 7419-13 (morning_report_flag): status stale: no action taken
- 15:30 7422-08 (morning_report_flag): status stale: no action taken
- 15:30 7424-20 (morning_report_flag): status stale: no action taken
- 15:45 7424-21 (morning_report_flag): status unknown: no action taken
