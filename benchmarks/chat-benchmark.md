# Server 4 · Global chat benchmark

**240 concurrent sessions verified** · **985 messages stored** · **163,640 recipient deliveries verified**

Both runs passed. The configured limit was 100 sessions. The exploratory
run raised only the temporary listener's limit to 240. The next connection
was refused in both runs. Neither run established the saturation point.

## Sustained delivery samples

Each row covers a 15-second schedule with one message per participant in a
single room. Latencies are in milliseconds from client send. Acknowledgements
include the database write. Delivery measures arrival at each other client.

| Sessions | New logins | Ready p95 | Messages | Deliveries | Ack p95 | Delivery p95 | Slowest delivery |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 25 | 25 | 460.21 | 25 | 600 | 4.63 | 4.22 | 4.75 |
| 50 | 25 | 388.39 | 50 | 2,450 | 6.77 | 6.14 | 8.21 |
| 100 | 50 | 409.09 | 100 | 9,900 | 9.75 | 8.70 | 14.66 |
| 150 | 150 | 398.41 | 150 | 22,350 | 17.06 | 15.11 | 19.94 |
| 240 | 90 | 398.56 | 240 | 57,360 | 15.65 | 12.91 | 26.06 |

## Higher message rate and sequential sends

| Sessions | Pattern | Sent | Deliveries | Ack p95 (ms) | Delivery p95 (ms) | Elapsed (s) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 100 | 20 messages/s | 200 | 19,800 | 9.33 | 7.90 | 9.957 |
| 240 | 20 messages/s | 200 | 47,800 | 14.69 | 12.37 | 9.962 |
| 100 | One sender waiting for each reply | 10 | 990 | 4.99 | 4.07 | 0.040 |
| 240 | One sender waiting for each reply | 10 | 2,390 | 13.03 | 10.98 | 0.091 |

At 240 users each accepted post has 239 recipients. At 20 posts/s that
requires 4,780 deliveries/s. All expected recipients received each message
exactly once. The database checks counted 385 and 600 rows respectively.

## Scope and reproducibility

The [original CLI scenarios](../server4/README.md#chat-load-test) used the
local Server 4 checkout based on `6b2ba8b`, Ubuntu with 2 vCPUs and about
4 GiB RAM. The client generator shared the host with the disposable server
and PostgreSQL. Login concurrency was two. No TLS, internet routing, Nginx,
file verification, voice or durable fsync was measured. Host utilization was
not recorded. These are single short samples. Differences between adjacent
rows can reflect scheduling noise. The timed panel workload is separate.

Keep the live limit unchanged until repeated longer runs under realistic
network and storage conditions establish enough headroom.
