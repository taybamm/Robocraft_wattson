# Wattson daily report: 2026-09-09

SIMULATED: virtual PCs only. Energy values are simulated; the LLM's own energy is estimated from token counts.

## Energy

- No control: 19.22 kWh (simulated)
- With Wattson (PCs): 12.10 kWh (simulated)
- Wattson's own use: host 0.24 kWh (estimate), LLM 0.0281 kWh for 56,271 tokens (estimate)
- **Net saving: 6.86 kWh**

## Decisions

| Step | Count |
|---|---:|
| Planner proposed a power action (sleep/shutdown) | 154 |
| Policy allowed without approval | 154 |
| Policy: needs human approval at plan time | 0 |
| Policy blocked | 0 |
| Approval requests sent | 0 |
| Human approved / rejected / expired | 0 / 0 / 0 |
| Executed: sleep / shutdown / wake | 13 / 82 / 71 |

## End of day (16:00)

- Without Wattson the technician shuts down 80 PCs by hand.
- Wattson shut down 17; 23 are left for the technician (admin, protected, no verified Wake-on-LAN, or asleep).

## Per lab

| Lab | No control kWh | Wattson PCs kWh | Saving kWh | Executed | Not ready | Flagged |
|---|---:|---:|---:|---:|---:|---:|
| 7419 | 5.57 | 4.65 | 0.92 | 40 | 2 | 3 |
| 7420 | 1.78 | 0.34 | 1.44 | 9 | 0 | 4 |
| 7422 | 4.00 | 2.95 | 1.04 | 59 | 4 | 1 |
| 7424 | 1.71 | 0.32 | 1.40 | 9 | 0 | 3 |
| 7426 | 3.94 | 2.73 | 1.21 | 26 | 2 | 2 |
| 7428 | 2.21 | 1.11 | 1.10 | 23 | 1 | 2 |

## Alerts

- 09:00 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:00 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:30 7426-05 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:30 7426-10 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7419-09 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:00 7419-20 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 11:30 7428-08 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 15:00 7422-03 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 15:00 7422-07 (pc_not_ready_at_class_start): class started and the PC was not on; a student has to switch it on
- 09:15 7419-24 (morning_report_flag): status unknown: no action taken
- 09:15 7426-25 (morning_report_flag): status unknown: no action taken
- 09:30 7424-02 (morning_report_flag): status stale: no action taken
- 09:30 7426-28 (morning_report_flag): status unknown: no action taken
- 09:30 7428-20 (morning_report_flag): status stale: no action taken
- 10:15 7420-ADMIN (morning_report_flag): status unknown: no action taken
- 10:45 7419-20 (morning_report_flag): status stale: no action taken
- 11:15 7422-02 (morning_report_flag): status stale: no action taken
- 13:15 7420-25 (morning_report_flag): status unknown: no action taken
- 13:15 7424-22 (morning_report_flag): status stale: no action taken
- 13:45 7419-16 (morning_report_flag): status unknown: no action taken
- 14:30 7420-09 (morning_report_flag): status stale: no action taken
- 14:45 7420-05 (morning_report_flag): status unknown: no action taken
- 15:00 7428-01 (morning_report_flag): status stale: no action taken
- 15:30 7424-20 (morning_report_flag): status unknown: no action taken
