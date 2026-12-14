# Wattson daily report: 2026-09-10

SIMULATED: virtual PCs only. Energy values are simulated; the LLM's own energy is estimated from token counts.

## Energy

- No control: 20.05 kWh (simulated)
- With Wattson (PCs): 15.44 kWh (simulated)
- Wattson's own use: host 0.24 kWh (estimate), LLM 0.0286 kWh for 57,184 tokens (estimate)
- **Net saving: 4.34 kWh**

## Decisions

| Step | Count |
|---|---:|
| Planner proposed a power action (sleep/shutdown) | 154 |
| Policy allowed without approval | 154 |
| Policy: needs human approval at plan time | 0 |
| Policy blocked | 0 |
| Approval requests sent | 0 |
| Human approved / rejected / expired | 0 / 0 / 0 |
| Executed: sleep / shutdown / wake | 12 / 85 / 127 |

## End of day (16:00)

- Without Wattson the technician shuts down 73 PCs by hand.
- Wattson shut down 23; 21 are left for the technician (admin, protected, no verified Wake-on-LAN, or asleep).

## Per lab

| Lab | No control kWh | Wattson PCs kWh | Saving kWh | Executed | Not ready | Flagged |
|---|---:|---:|---:|---:|---:|---:|
| 7419 | 2.37 | 1.76 | 0.62 | 28 | 3 | 4 |
| 7420 | 1.28 | 0.34 | 0.94 | 6 | 0 | 6 |
| 7422 | 3.29 | 2.58 | 0.70 | 39 | 6 | 7 |
| 7424 | 6.46 | 5.53 | 0.94 | 49 | 0 | 2 |
| 7426 | 2.67 | 1.95 | 0.72 | 26 | 1 | 6 |
| 7428 | 3.98 | 3.29 | 0.69 | 76 | 3 | 4 |

## Alerts

- 09:00 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7428-13 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 10:30 7428-17 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7422-02 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7422-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:30 7419-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:30 7419-14 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:30 7419-22 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 13:30 7426-16 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 15:00 7428-13 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 08:15 7426-16 (morning_report_flag): status unknown: no action taken
- 09:15 7419-12 (morning_report_flag): status stale: no action taken
- 09:15 7422-10 (morning_report_flag): status unknown: no action taken
- 09:30 7419-19 (morning_report_flag): status unknown: no action taken
- 09:30 7420-09 (morning_report_flag): status stale: no action taken
- 09:30 7426-14 (morning_report_flag): status unknown: no action taken
- 09:45 7422-28 (morning_report_flag): status stale, unknown: no action taken
- 09:45 7426-26 (morning_report_flag): status stale: no action taken
- 10:15 7422-19 (morning_report_flag): status stale: no action taken
- 10:15 7426-21 (morning_report_flag): status stale: no action taken
- 10:15 7428-17 (morning_report_flag): status stale, unknown: no action taken
- 10:30 7420-ADMIN (morning_report_flag): status stale: no action taken
- 10:30 7428-04 (morning_report_flag): status unknown: no action taken
- 10:45 7422-02 (morning_report_flag): status stale: no action taken
- 10:45 7422-08 (morning_report_flag): status stale: no action taken
- 11:00 7419-01 (morning_report_flag): status unknown: no action taken
- 11:00 7419-15 (morning_report_flag): status unknown: no action taken
- 11:15 7422-18 (morning_report_flag): status unknown: no action taken
- 11:45 7420-25 (morning_report_flag): status stale: no action taken
- 12:00 7424-02 (morning_report_flag): status unknown: no action taken
- 12:30 7422-07 (morning_report_flag): status unknown: no action taken
- 12:30 7426-28 (morning_report_flag): status unknown: no action taken
- 13:30 7420-21 (morning_report_flag): status stale: no action taken
- 13:45 7428-11 (morning_report_flag): status unknown: no action taken
- 14:00 7428-05 (morning_report_flag): status unknown: no action taken
- 14:15 7424-10 (morning_report_flag): status unknown: no action taken
- 14:30 7420-15 (morning_report_flag): status unknown: no action taken
- 15:30 7420-26 (morning_report_flag): status stale: no action taken
- 15:45 7426-23 (morning_report_flag): status unknown: no action taken
