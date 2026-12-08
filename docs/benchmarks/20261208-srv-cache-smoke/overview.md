# Controlled cache experiment results

Smoke only.

|Scenario|Nodes|Threads|Mode|Rounds|Success QPS median [min,max]|P99 ms median [min,max]|Errors|
|---|---:|---:|---|---:|---|---|---:|
|mixed|1|8|full|1|1130.10 [1130.10,1130.10]|81 [81,81]|0|
|mixed|1|8|local-redis|1|953.70 [953.70,953.70]|83 [83,83]|0|
|mixed|1|8|redis|1|786.70 [786.70,786.70]|76 [76,76]|0|

Raw cases contain JMX, raw/measurement JTL, dashboard, actual configuration, metrics, Docker stats, JMeter CPU/RSS and Java GC logs.
Counter hit rates and source loads use scrape boundaries and are approximate. Docker CPU 100% represents about one logical CPU; dual nodes have twice the application CPU allowance.
The same host generates load and hosts Docker; these are closed-loop comparisons, not production capacity.

## Evidence
- [full-mixed-n1-c8-r1](full-mixed-n1-c8-r1/summary.json)
- [local-redis-mixed-n1-c8-r1](local-redis-mixed-n1-c8-r1/summary.json)
- [redis-mixed-n1-c8-r1](redis-mixed-n1-c8-r1/summary.json)
