# Server 4 · Chat benchmark

**Passed** · 2026-12-31 05-35-45 UTC

Source package SHA-256 `57c3aa9590afb9b258bc235ce02aa97231dd3ca29021ee3a8bcff64ba0c38408`

Target: 1000 users · 15 s · 3 messages/s

Ready: 1000 users · login p95 686.44 ms

Verified windows: 15 · stored rows checked: 45

Recipient deliveries: 44,955

Two parallel logins, followed by rotating senders in one global room. The timer starts after login. Both generator and disposable server run on the same Ubuntu host. CPU and memory include other workloads. PostgreSQL fsync, public TLS, file verification and voice are excluded. Only a passed run has completed all final checks.

Peak host CPU: 100.0% · RAM: 30.6% (includes ramp-up)

Worst one-second delivery p95: 70.83 ms

Slowest delivery: 72.3 ms

| Second | Sent | Delivered | Ack p95 ms | Delivery p95 ms | CPU % | RAM % |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | 2997 | 63.91 | 62.19 | 18.2 | 29.8 |
| 2 | 3 | 2997 | 70.26 | 68.79 | 21.9 | 29.4 |
| 3 | 3 | 2997 | 48.02 | 46.65 | 18.1 | 29.4 |
| 4 | 3 | 2997 | 71.22 | 68.52 | 22.2 | 28.6 |
| 5 | 3 | 2997 | 69.03 | 66.07 | 20.0 | 28.2 |
| 6 | 3 | 2997 | 61.48 | 60.01 | 21.1 | 28.2 |
| 7 | 3 | 2997 | 56.7 | 54.23 | 17.7 | 27.7 |
| 8 | 3 | 2997 | 56.6 | 54.62 | 18.5 | 27.4 |
| 9 | 3 | 2997 | 50.19 | 48.63 | 17.3 | 27.0 |
| 10 | 3 | 2997 | 63.18 | 58.58 | 19.6 | 26.6 |
| 11 | 3 | 2997 | 54.02 | 50.7 | 17.6 | 26.6 |
| 12 | 3 | 2997 | 69.51 | 68.0 | 18.7 | 26.5 |
| 13 | 3 | 2997 | 54.6 | 53.42 | 17.6 | 26.5 |
| 14 | 3 | 2997 | 71.84 | 69.51 | 21.5 | 26.5 |
| 15 | 3 | 2997 | 72.5 | 70.83 | 20.8 | 26.5 |
