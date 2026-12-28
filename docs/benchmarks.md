# Phase 2 storage check

Windows 11 build 26300, one CLI process per interpreter. Run python benchmarks/storage.py in each environment. The counter is checked at all 100000 observations along with SQLite integrity. 1001 checkpoints, queue peak 512, zero dropped accepted observations on both runs. RSS includes target and recorder. Session and RSS samples every 50 ms can miss peaks. Lookup p95 uses 200 indexed requests after streaming all states.

| CPython | seconds | DB bytes | sampled session bytes | sampled child RSS bytes | pressure checks | warm lookup p95 ms |
|---|---:|---:|---:|---:|---:|---:|
|3.12.8|13.530|41889792|41964064|33275904|388|0.804|
|3.13.1|14.598|41897984|41972256|33595392|387|0.749|

See the repeated local workload measurements below. Hosted CI hardware remains unmeasured.

## Release audit rerun

The same Windows counter and validation with the later schema and additional instrumentation. Each version observed 100,000 events, 1,001 checkpoints, queue peak 512 and zero drops. These are individual runs on a shared workstation.

| CPython | seconds | DB bytes | sampled session bytes | sampled child RSS bytes | pressure checks | warm lookup p95 ms |
|---|---:|---:|---:|---:|---:|---:|
|3.12.8|20.865|45350912|45512642|37519360|389|1.878|
|3.13.1|18.341|45334528|45615042|38834176|388|1.695|

In scripts/browser_check.py --large, Chromium filled the event number six times (999, 25000, 1234, 98765, 202 and 99999) in 131 ms including the wait for 49998 to appear. Step back showed 49997. The test also checked missing source. This single measurement includes browser automation overhead and does not establish a latency percentile.


## Repeated workload measurements

[Raw Windows measurements](workloads-windows.json) from CPython 3.12.8 on AMD64, 4 logical processors, 7.7 GiB installed RAM. Reproduce with `python benchmarks/workloads.py --output measurements.json`. Each row excludes one warmup and measures five separate runs. Nearest-rank p95 is the largest of five, so it is sensitive to system load. The request case calls an in-process order handler without network I/O. The pytest case disables automatic plugin loading and explicitly enables PyForix for recorded modes.

Times include startup, imports, workload and shutdown. The standard and deep modes include line observations. Lightweight omits these, so rates differ by design. RSS is the maximum sampled sum of parent and immediate child working sets at approximately 10 ms intervals. This may count shared pages twice. Database sizes use the first measured run and a compacted private clone. Full snapshots replace every delta with the reconstructed state, keeping all other metadata and indices and compacting again. Small traces can cost more with deltas.

| Fixture | Mode | Median s | p95 s | Sampled MiB | Events/s | DB bytes/event | DB KiB | Full KiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| loop | vanilla | 0.070 | 0.094 | 14.5 | — | — | — | — |
| loop | standard | 2.540 | 2.769 | 40.5 | 947 | 513 | 1204 | 1168 |
| loop | lightweight | 1.726 | 2.105 | 40.4 | 1 | 61440 | 120 | 120 |
| loop | deep | 1.860 | 2.502 | 40.3 | 1293 | 513 | 1204 | 1168 |
| recursion | vanilla | 0.137 | 0.172 | 14.4 | — | — | — | — |
| recursion | standard | 1.843 | 1.947 | 40.3 | 336 | 661 | 400 | 2232 |
| recursion | lightweight | 1.361 | 1.412 | 40.4 | 295 | 744 | 292 | 1384 |
| recursion | deep | 1.404 | 1.503 | 40.3 | 441 | 661 | 400 | 2232 |
| mutation | vanilla | 0.092 | 0.103 | 14.5 | — | — | — | — |
| mutation | standard | 1.249 | 1.291 | 40.3 | 261 | 1156 | 368 | 500 |
| mutation | lightweight | 1.876 | 2.106 | 40.4 | 1 | 61440 | 120 | 120 |
| mutation | deep | 1.252 | 1.308 | 40.4 | 260 | 1156 | 368 | 500 |
| request | vanilla | 0.069 | 0.079 | 14.5 | — | — | — | — |
| request | standard | 1.900 | 1.989 | 40.4 | 381 | 645 | 456 | 644 |
| request | lightweight | 1.287 | 1.804 | 40.5 | 188 | 829 | 196 | 224 |
| request | deep | 2.018 | 2.659 | 40.3 | 359 | 645 | 456 | 644 |
| pytest | vanilla | 0.691 | 0.718 | 37.2 | — | — | — | — |
| pytest | standard | 0.940 | 0.986 | 43.5 | 112 | 1560 | 160 | 156 |
| pytest | lightweight | 0.956 | 1.405 | 43.5 | 2 | 61440 | 120 | 120 |
| pytest | deep | 1.405 | 1.745 | 43.6 | 75 | 1560 | 160 | 156 |

## Schema 4 verification

Repeated the 100,000-observation counter on the release audit code, alongside other local verification. Both runs reached the configured event limit, wrote 1,001 checkpoints, peaked at 512 queued observations, dropped zero accepted events and matched every expected counter value.

| CPython | seconds | DB bytes | sampled session bytes | sampled child RSS bytes | pressure checks | warm lookup p95 ms |
|---|---:|---:|---:|---:|---:|---:|
|3.12.8|30.440|45371392|45663882|37515264|396|1.762|
|3.13.1|22.284|45363200|45406146|38617088|388|1.267|

Both p95 values are below the 100 ms local lookup target. The CLI produced approximately 3,285 and 4,488 observations per second respectively. These single runs do not isolate interpreter performance. The Chromium six-jump check varied from 113 to 519 ms across iterations during development. One expanded browser run took 352 ms for the six jumps and checked the expected final value, step back, variable history, reload, settings and documentation navigation.

The rebuilt wheel using the Windows selector loop completed the same six jumps in 488 ms, including the wait for the final value. This run also verified private notes were absent from the export and that the imported copy could be removed independently.
