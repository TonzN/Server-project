# Server 4 · Chat benchmark

**Passed** · 2026-12-31 05-49-31 UTC

Traffic only · synthetic credentials, Argon2 excluded. Do not compare login times.

Source package SHA-256 `1c626e1b9bc33a5c6e5ead0f2a493e956c920df13c2daceb2b109070e45fdaf1`

Target: 1000 users · 30 s · 10 messages/s

Ready: 1000 users · login p95 38.21 ms

Verified windows: 30 · stored rows checked: 300

Recipient deliveries: 299,700

Login batch size 6, followed by rotating senders in one global room. The timer starts after login. Both generator and disposable server run on the same Ubuntu host. CPU and memory include other workloads. PostgreSQL fsync, public TLS, file verification and voice are excluded. Only a passed run has completed all final checks.

Ramp: 6.408 s · 156.05 users/s

## Server queues

Wait times cover admitted requests that queued. Work is elapsed handler time per request. Login includes two requests per user.

| Queue | Peak waiting | Queued | Mean wait ms | Max wait ms | Mean work ms | Finished | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| login | 4 | 1666 | 3.47 | 18.35 | 3.11 | 2000 | 0 |
| message | 0 | 0 | 0.0 | 0.0 | 27.49 | 300 | 0 |
| dispatch | 2 | 202 | 0.72 | 2.24 | 2.94 | 3000 | 0 |

Peak host CPU: 79.3% · RAM: 23.6% (includes ramp-up)

Worst one-second delivery p95: 80.75 ms

Slowest delivery: 88.64 ms

| Second | Sent | Delivered | Ack p95 ms | Delivery p95 ms | CPU % | RAM % |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 10 | 9990 | 68.39 | 64.45 | 43.8 | 22.8 |
| 2 | 10 | 9990 | 79.93 | 73.76 | 46.8 | 22.8 |
| 3 | 10 | 9990 | 88.69 | 80.75 | 49.5 | 22.8 |
| 4 | 10 | 9990 | 85.03 | 62.03 | 47.3 | 22.9 |
| 5 | 10 | 9990 | 64.87 | 58.02 | 44.9 | 22.9 |
| 6 | 10 | 9990 | 48.6 | 44.01 | 34.8 | 23.0 |
| 7 | 10 | 9990 | 54.94 | 40.74 | 34.2 | 23.0 |
| 8 | 10 | 9990 | 58.71 | 50.54 | 40.8 | 23.0 |
| 9 | 10 | 9990 | 44.67 | 40.82 | 37.4 | 23.0 |
| 10 | 10 | 9990 | 45.26 | 36.93 | 35.0 | 23.0 |
| 11 | 10 | 9990 | 56.18 | 49.33 | 36.2 | 23.0 |
| 12 | 10 | 9990 | 69.45 | 57.38 | 38.6 | 23.1 |
| 13 | 10 | 9990 | 45.58 | 41.07 | 36.4 | 23.1 |
| 14 | 10 | 9990 | 49.8 | 43.33 | 38.4 | 23.1 |
| 15 | 10 | 9990 | 42.03 | 35.44 | 37.9 | 23.1 |
| 16 | 10 | 9990 | 55.24 | 43.15 | 39.6 | 23.2 |
| 17 | 10 | 9990 | 47.0 | 39.68 | 38.8 | 23.2 |
| 18 | 10 | 9990 | 55.76 | 50.71 | 38.3 | 23.2 |
| 19 | 10 | 9990 | 48.51 | 45.31 | 39.5 | 23.3 |
| 20 | 10 | 9990 | 51.75 | 48.77 | 41.2 | 23.3 |
| 21 | 10 | 9990 | 48.84 | 44.4 | 40.3 | 23.3 |
| 22 | 10 | 9990 | 61.04 | 53.3 | 39.0 | 23.3 |
| 23 | 10 | 9990 | 46.73 | 39.86 | 36.2 | 23.4 |
| 24 | 10 | 9990 | 50.51 | 40.2 | 36.7 | 23.4 |
| 25 | 10 | 9990 | 58.93 | 50.25 | 37.2 | 23.5 |
| 26 | 10 | 9990 | 53.29 | 49.5 | 37.4 | 23.5 |
| 27 | 10 | 9990 | 53.53 | 47.58 | 39.7 | 23.5 |
| 28 | 10 | 9990 | 51.47 | 42.86 | 36.7 | 23.5 |
| 29 | 10 | 9990 | 51.37 | 46.47 | 37.8 | 23.6 |
| 30 | 10 | 9990 | 45.45 | 39.92 | 36.2 | 23.6 |
