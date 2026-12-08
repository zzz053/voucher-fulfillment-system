# Controlled cache experiment results

Matrix: core (37 cases). Warmup 20 s, measured 60 s per main case; three alternating rounds. Off is a separate diagnostic.

|Scenario|Nodes|Threads|Mode|Rounds|Success QPS median [min,max]|P99 ms median [min,max]|Errors|
|---|---:|---:|---|---:|---|---|---:|
|mixed|1|8|off|1|1444.43 [1444.43,1444.43]|72 [72,72]|0|
|mixed|1|32|full|3|972.40 [950.68,1091.80]|178 [106,183]|0|
|mixed|1|32|local-redis|3|1295.37 [1243.68,1515.18]|101 [97,102]|0|
|mixed|1|32|redis|3|1028.92 [933.32,1248.30]|99 [93,101]|0|
|mixed|1|64|full|3|1148.12 [705.42,1225.38]|200 [198,496]|0|
|mixed|1|64|local-redis|3|1161.50 [934.37,1273.77]|203 [195,205]|0|
|mixed|1|64|redis|3|902.88 [890.50,932.47]|196 [194,196]|0|
|mixed|2|32|full|3|3047.10 [3024.63,3185.43]|87 [87,87]|0|
|mixed|2|32|local-redis|3|3288.03 [3281.57,3514.27]|86 [85,86]|0|
|mixed|2|32|redis|3|3033.35 [2901.48,3037.07]|82 [82,82]|0|
|update|1|32|full|3|997.55 [927.43,1276.57]|191 [104,194]|0|
|update|1|32|local-redis|3|1306.63 [1160.77,1318.03]|104 [103,104]|0|
|update|1|32|redis|3|1139.00 [1112.87,1154.95]|99 [97,101]|0|

Raw cases contain JMX, raw/measurement JTL, dashboard, actual configuration, metrics, Docker stats, JMeter CPU/RSS and Java GC logs.
Counter hit rates and source loads use scrape boundaries and are approximate. Docker CPU 100% represents about one logical CPU; dual nodes have twice the application CPU allowance.
The same host generates load and hosts Docker; these are closed-loop comparisons, not production capacity.

## Evidence
- [full-mixed-n1-c32-r1](full-mixed-n1-c32-r1/summary.json)
- [full-mixed-n1-c32-r2](full-mixed-n1-c32-r2/summary.json)
- [full-mixed-n1-c32-r3](full-mixed-n1-c32-r3/summary.json)
- [full-mixed-n1-c64-r1](full-mixed-n1-c64-r1/summary.json)
- [full-mixed-n1-c64-r2](full-mixed-n1-c64-r2/summary.json)
- [full-mixed-n1-c64-r3](full-mixed-n1-c64-r3/summary.json)
- [full-mixed-n2-c32-r1](full-mixed-n2-c32-r1/summary.json)
- [full-mixed-n2-c32-r2](full-mixed-n2-c32-r2/summary.json)
- [full-mixed-n2-c32-r3](full-mixed-n2-c32-r3/summary.json)
- [full-update-n1-c32-r1](full-update-n1-c32-r1/summary.json)
- [full-update-n1-c32-r2](full-update-n1-c32-r2/summary.json)
- [full-update-n1-c32-r3](full-update-n1-c32-r3/summary.json)
- [local-redis-mixed-n1-c32-r1](local-redis-mixed-n1-c32-r1/summary.json)
- [local-redis-mixed-n1-c32-r2](local-redis-mixed-n1-c32-r2/summary.json)
- [local-redis-mixed-n1-c32-r3](local-redis-mixed-n1-c32-r3/summary.json)
- [local-redis-mixed-n1-c64-r1](local-redis-mixed-n1-c64-r1/summary.json)
- [local-redis-mixed-n1-c64-r2](local-redis-mixed-n1-c64-r2/summary.json)
- [local-redis-mixed-n1-c64-r3](local-redis-mixed-n1-c64-r3/summary.json)
- [local-redis-mixed-n2-c32-r1](local-redis-mixed-n2-c32-r1/summary.json)
- [local-redis-mixed-n2-c32-r2](local-redis-mixed-n2-c32-r2/summary.json)
- [local-redis-mixed-n2-c32-r3](local-redis-mixed-n2-c32-r3/summary.json)
- [local-redis-update-n1-c32-r1](local-redis-update-n1-c32-r1/summary.json)
- [local-redis-update-n1-c32-r2](local-redis-update-n1-c32-r2/summary.json)
- [local-redis-update-n1-c32-r3](local-redis-update-n1-c32-r3/summary.json)
- [off-mixed-n1-c8-r1](off-mixed-n1-c8-r1/summary.json)
- [redis-mixed-n1-c32-r1](redis-mixed-n1-c32-r1/summary.json)
- [redis-mixed-n1-c32-r2](redis-mixed-n1-c32-r2/summary.json)
- [redis-mixed-n1-c32-r3](redis-mixed-n1-c32-r3/summary.json)
- [redis-mixed-n1-c64-r1](redis-mixed-n1-c64-r1/summary.json)
- [redis-mixed-n1-c64-r2](redis-mixed-n1-c64-r2/summary.json)
- [redis-mixed-n1-c64-r3](redis-mixed-n1-c64-r3/summary.json)
- [redis-mixed-n2-c32-r1](redis-mixed-n2-c32-r1/summary.json)
- [redis-mixed-n2-c32-r2](redis-mixed-n2-c32-r2/summary.json)
- [redis-mixed-n2-c32-r3](redis-mixed-n2-c32-r3/summary.json)
- [redis-update-n1-c32-r1](redis-update-n1-c32-r1/summary.json)
- [redis-update-n1-c32-r2](redis-update-n1-c32-r2/summary.json)
- [redis-update-n1-c32-r3](redis-update-n1-c32-r3/summary.json)
