# Server 4 global chat benchmarks

31 December 2026 · Ubuntu · 2 vCPUs · 4 GiB RAM · One WebSocket server process

**5,000 sessions shared one room** in [run 4](benchmark4.md). The server stored 105 posts and the generator verified 524,895 deliveries over 35 scheduled seconds. [Run 3](benchmark3.md) put more pressure on message delivery. With half as many sessions and over three times as many posts per second, it produced 874,650 deliveries over the same test duration.

All four panel runs passed. Together they cover **800 stored posts and 1,744,200 verified deliveries**. Each run used a fresh test database. The configured service limit remains 100 connections.

## Results

Each link opens the original panel export. A post goes to everyone in the room except its sender. The target delivery rate is therefore the total posts per second multiplied by the number of other sessions.

| Run | Sessions | Mode | Duration | Posts/s | Target deliveries/s | Stored posts | Verified deliveries |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| [1](benchmark.md) | 1,000 | Full login | 15 s | 3 | 2,997 | 45 | 44,955 |
| [2](benchmark2.md) | 1,000 | Traffic only | 30 s | 10 | 9,990 | 300 | 299,700 |
| [3](benchmark3.md) | 2,500 | Traffic only | 35 s | 10 | 24,990 | 350 | 874,650 |
| [4](benchmark4.md) | 5,000 | Traffic only | 35 s | 3 | 14,997 | 105 | 524,895 |

The [earlier CLI baseline](chat-benchmark.md) covers 25–240 sessions, connection limits and sequential sends. Its workloads and totals are separate from the table above.

## Latency and host utilization

![CPU and delivery latency in runs 3 and 4 across all 35 scheduled windows](workloads.svg)

| Run | Mean CPU | Mean RAM | Mean window p95 | Worst window p95 | Slowest delivery |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 19.39% | 27.66% | 60.05 ms | 70.83 ms | 72.30 ms |
| 2 | 39.22% | 23.18% | 48.69 ms | 80.75 ms | 88.64 ms |
| 3 | 87.71% | 31.47% | 288.06 ms | 533.18 ms | 565.63 ms |
| 4 | 72.52% | 44.51% | 226.91 ms | 466.71 ms | 486.15 ms |

The means use the per-window rows in each export, excluding ramp-up. Each window has equal weight. Averaging window p95 values describes variation between windows. A run-wide p95 would require the underlying delivery samples. The panel samples peak host utilization separately, so a window can exceed the peak reported by that sampler.

**Run 4 used more memory. Run 3 used more CPU.** Both ran the same source package with eight parallel sign-ins per batch. The larger room needed more work per post, but the lower posting rate gave the server more time between posts. Both the participant count and posting rate changed, so these runs cannot isolate the effect of either variable.

## Queue behavior and pacing

| Run | Writes that waited | Peak waiting writes | Mean wait when queued | Mean write handler time | Largest send delay |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2 | 0 / 300 | 0 | — | 27.49 ms | Unrecorded |
| 3 | 10 / 350 | 2 | 102.84 ms | 112.91 ms | 650.20 ms |
| 4 | 0 / 105 | 0 | — | 150.96 ms | 105.11 ms |

Run 1 predates queue measurements. Runs 2–4 reported zero rejections across login, message and dispatch queues. The [queue limits](../server4/docs/data-flow.md#bounded-dispatch) allow four message handlers to run concurrently. A handler can be busy even when nobody is waiting.

The **send delay** measures how late the generator started a request. Delivery latency starts at the actual send. Windows can overlap while the generator verifies earlier messages, so a passed run verifies the total deliveries for every scheduled window without guaranteeing even spacing in wall-clock time.

Two earlier 2,500-session attempts stopped after falling behind schedule. The generator subsequently staggered heartbeat groups independently and allowed overlapping verification. Those interrupted runs are excluded. Comparing the four exports cannot establish a speedup caused by the queues alone.

## Reproduce and interpret

1. Follow the [control panel instructions](../server4/README.md#chat-load-test) with the corresponding table settings. Use login batches of 2, 6, 8 and 8 respectively. Each export records its source package digest. The first two packages differ from the last two.
2. The [generator](../tests/load_chat.py) opens loopback WebSockets and joins one global room. Full login verifies passwords with Argon2. Traffic only uses synthetic credentials while retaining session tokens, permissions, storage and delivery. Compare sign-in performance only within the same mode.
3. After ramp-up, senders rotate. The generator checks each expected recipient, final heartbeats and the database row count. It shares the VPS with the server and temporary PostgreSQL cluster. CPU and memory include all host processes.
4. To isolate the effect of room size, repeat 1,000, 2,500 and 5,000 sessions at 3 posts/s on the same build, with identical login settings and duration. Repeat each run and include failed attempts. Use a separate generator and production-like storage before setting a live service limit.

These short runs exercise global chat. They exclude internet transit, Nginx, TLS, Windows build verification, durable PostgreSQL fsync, voice and direct-message encryption. The largest run reached the panel's input ceiling. The sustained production limit remains unknown.
