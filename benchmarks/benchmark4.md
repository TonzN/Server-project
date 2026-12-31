# Server 4 · Chat benchmark

**Passed** · 2026-12-31 06-13-10 UTC

Traffic only · synthetic credentials, Argon2 excluded. Do not compare login times.

Source package SHA-256 `7b193e12a6afac5b08bbf7ddae2a774048392394e71f091a419b645811f1cdbc`

Target: 5000 users · 35 s · 3 messages/s

Ready: 5000 users · login p95 67.84 ms

Verified windows: 35 · stored rows checked: 105

Recipient deliveries: 524,895

Login batch size 8, followed by rotating senders in one global room. The timer starts after login. Both generator and disposable server run on the same Ubuntu host. CPU and memory include other workloads. PostgreSQL fsync, public TLS, file verification and voice are excluded. Only a passed run has completed all final checks.

Ramp: 41.532 s · 120.39 users/s

## Server queues

Wait times cover admitted requests that queued. Work is elapsed handler time per request. Login includes two requests per user.

| Queue | Peak waiting | Queued | Mean wait ms | Max wait ms | Mean work ms | Finished | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| login | 6 | 8747 | 7.67 | 222.41 | 4.55 | 10000 | 0 |
| message | 0 | 0 | 0.0 | 0.0 | 150.96 | 105 | 0 |
| dispatch | 4 | 1193 | 1.04 | 26.46 | 4.08 | 15000 | 0 |

Peak host CPU: 83.8% · RAM: 46.2% (includes ramp-up)

Largest send schedule delay: 105.11 ms (planned send to start of client request, excluding acknowledgement)

Worst one-second delivery p95: 466.71 ms

Slowest delivery: 486.15 ms

| Second | Sent | Delivered | Ack p95 ms | Delivery p95 ms | CPU % | RAM % |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | 14997 | 228.87 | 211.7 | 66.3 | 43.2 |
| 2 | 3 | 14997 | 283.45 | 272.49 | 69.7 | 42.6 |
| 3 | 3 | 14997 | 188.86 | 171.25 | 67.8 | 42.8 |
| 4 | 3 | 14997 | 234.46 | 224.23 | 69.8 | 42.9 |
| 5 | 3 | 14997 | 188.08 | 170.55 | 72.2 | 43.1 |
| 6 | 3 | 14997 | 292.3 | 281.83 | 74.2 | 43.3 |
| 7 | 3 | 14997 | 274.93 | 252.87 | 71.0 | 43.4 |
| 8 | 3 | 14997 | 284.44 | 273.11 | 78.6 | 43.5 |
| 9 | 3 | 14997 | 281.93 | 258.35 | 78.3 | 43.6 |
| 10 | 3 | 14997 | 261.01 | 224.8 | 73.4 | 43.7 |
| 11 | 3 | 14997 | 193.49 | 176.03 | 68.3 | 43.8 |
| 12 | 3 | 14997 | 258.58 | 238.52 | 74.2 | 43.9 |
| 13 | 3 | 14997 | 188.05 | 168.03 | 68.0 | 44.0 |
| 14 | 3 | 14997 | 252.35 | 232.77 | 68.8 | 44.1 |
| 15 | 3 | 14997 | 235.49 | 224.88 | 69.7 | 44.2 |
| 16 | 3 | 14997 | 207.98 | 187.54 | 70.3 | 44.3 |
| 17 | 3 | 14997 | 486.56 | 466.71 | 86.1 | 44.6 |
| 18 | 3 | 14997 | 209.5 | 161.2 | 66.7 | 44.6 |
| 19 | 3 | 14997 | 182.7 | 162.47 | 67.0 | 44.7 |
| 20 | 3 | 14997 | 172.94 | 164.66 | 69.0 | 44.8 |
| 21 | 3 | 14997 | 317.38 | 211.96 | 77.3 | 44.9 |
| 22 | 3 | 14997 | 261.84 | 249.51 | 82.7 | 45.1 |
| 23 | 3 | 14997 | 279.69 | 240.4 | 75.0 | 45.2 |
| 24 | 3 | 14997 | 194.43 | 184.44 | 73.2 | 45.3 |
| 25 | 3 | 14997 | 263.95 | 241.19 | 74.9 | 45.4 |
| 26 | 3 | 14997 | 224.62 | 192.91 | 69.7 | 45.4 |
| 27 | 3 | 14997 | 165.97 | 154.83 | 65.5 | 45.6 |
| 28 | 3 | 14997 | 214.24 | 204.64 | 67.3 | 45.7 |
| 29 | 3 | 14997 | 327.63 | 314.31 | 82.2 | 45.4 |
| 30 | 3 | 14997 | 437.48 | 422.76 | 81.7 | 45.5 |
| 31 | 3 | 14997 | 182.69 | 167.96 | 68.2 | 45.6 |
| 32 | 3 | 14997 | 241.49 | 231.07 | 72.5 | 45.7 |
| 33 | 3 | 14997 | 295.17 | 215.51 | 73.5 | 45.8 |
| 34 | 3 | 14997 | 262.29 | 170.8 | 72.2 | 46.0 |
| 35 | 3 | 14997 | 238.35 | 215.57 | 72.9 | 46.0 |
