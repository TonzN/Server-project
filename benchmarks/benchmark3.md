# Server 4 · Chat benchmark

**Passed** · 2026-12-31 06-08-29 UTC

Traffic only · synthetic credentials, Argon2 excluded. Do not compare login times.

Source package SHA-256 `7b193e12a6afac5b08bbf7ddae2a774048392394e71f091a419b645811f1cdbc`

Target: 2500 users · 35 s · 10 messages/s

Ready: 2500 users · login p95 56.72 ms

Verified windows: 35 · stored rows checked: 350

Recipient deliveries: 874,650

Login batch size 8, followed by rotating senders in one global room. The timer starts after login. Both generator and disposable server run on the same Ubuntu host. CPU and memory include other workloads. PostgreSQL fsync, public TLS, file verification and voice are excluded. Only a passed run has completed all final checks.

Ramp: 16.544 s · 151.11 users/s

## Server queues

Wait times cover admitted requests that queued. Work is elapsed handler time per request. Login includes two requests per user.

| Queue | Peak waiting | Queued | Mean wait ms | Max wait ms | Mean work ms | Finished | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| login | 6 | 4374 | 6.5 | 63.35 | 3.82 | 5000 | 0 |
| message | 2 | 10 | 102.84 | 248.91 | 112.91 | 350 | 0 |
| dispatch | 4 | 540 | 0.93 | 34.47 | 3.51 | 7500 | 0 |

Peak host CPU: 100.0% · RAM: 32.7% (includes ramp-up)

Largest send schedule delay: 650.2 ms (planned send to start of client request, excluding acknowledgement)

Worst one-second delivery p95: 533.18 ms

Slowest delivery: 565.63 ms

| Second | Sent | Delivered | Ack p95 ms | Delivery p95 ms | CPU % | RAM % |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 10 | 24990 | 513.28 | 483.73 | 83.5 | 30.4 |
| 2 | 10 | 24990 | 650.51 | 533.18 | 87.9 | 30.5 |
| 3 | 10 | 24990 | 505.71 | 473.95 | 95.1 | 30.7 |
| 4 | 10 | 24990 | 477.69 | 385.54 | 92.5 | 30.8 |
| 5 | 10 | 24990 | 372.13 | 354.81 | 91.1 | 30.8 |
| 6 | 10 | 24990 | 398.55 | 381.64 | 85.1 | 30.8 |
| 7 | 10 | 24990 | 470.82 | 437.75 | 97.5 | 30.8 |
| 8 | 10 | 24990 | 497.68 | 473.74 | 87.0 | 31.0 |
| 9 | 10 | 24990 | 582.16 | 497.04 | 67.5 | 31.0 |
| 10 | 10 | 24990 | 445.34 | 412.07 | 94.7 | 31.0 |
| 11 | 10 | 24990 | 438.54 | 406.84 | 94.5 | 31.1 |
| 12 | 10 | 24990 | 403.4 | 318.3 | 88.5 | 31.2 |
| 13 | 10 | 24990 | 331.54 | 314.78 | 89.5 | 31.2 |
| 14 | 10 | 24990 | 511.99 | 430.37 | 89.8 | 31.3 |
| 15 | 10 | 24990 | 494.92 | 406.86 | 94.8 | 31.4 |
| 16 | 10 | 24990 | 466.91 | 346.75 | 87.9 | 31.4 |
| 17 | 10 | 24990 | 465.91 | 443.65 | 92.2 | 31.5 |
| 18 | 10 | 24990 | 518.56 | 415.49 | 85.3 | 31.5 |
| 19 | 10 | 24990 | 317.82 | 295.86 | 94.9 | 31.6 |
| 20 | 10 | 24990 | 377.6 | 260.6 | 92.4 | 31.6 |
| 21 | 10 | 24990 | 191.71 | 160.51 | 89.4 | 31.7 |
| 22 | 10 | 24990 | 128.28 | 119.24 | 83.0 | 31.7 |
| 23 | 10 | 24990 | 98.14 | 88.64 | 83.6 | 31.7 |
| 24 | 10 | 24990 | 120.61 | 108.26 | 84.8 | 31.8 |
| 25 | 10 | 24990 | 227.19 | 194.74 | 84.7 | 31.8 |
| 26 | 10 | 24990 | 85.97 | 80.42 | 83.7 | 31.9 |
| 27 | 10 | 24990 | 117.43 | 99.93 | 82.0 | 31.9 |
| 28 | 10 | 24990 | 186.13 | 154.73 | 89.0 | 32.0 |
| 29 | 10 | 24990 | 104.27 | 96.58 | 87.0 | 32.0 |
| 30 | 10 | 24990 | 112.33 | 98.18 | 83.3 | 32.1 |
| 31 | 10 | 24990 | 119.04 | 104.89 | 83.8 | 32.1 |
| 32 | 10 | 24990 | 117.93 | 101.83 | 83.3 | 32.2 |
| 33 | 10 | 24990 | 214.1 | 205.07 | 88.9 | 32.3 |
| 34 | 10 | 24990 | 231.47 | 196.2 | 86.3 | 32.4 |
| 35 | 10 | 24990 | 228.97 | 199.97 | 85.2 | 32.4 |
