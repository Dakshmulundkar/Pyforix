# Local performance checks

## Compact 0.1.3 storage and distribution

Windows 11, CPython 3.14.3. Run `python benchmarks/storage.py --million` with the development dependencies. The synthetic counter uses a 1 GiB budget. It stops capture at one million observations and saves one terminal marker. Every state matched the independent arithmetic oracle. SQLite integrity and foreign keys passed. There were 10,001 checkpoints, zero gaps, zero dropped events and 5,333 queue pressure checks. Peak queue occupancy was 512. The database occupied 305,811,456 bytes, about 306 bytes per observation. Sampled session size reached 305,993,450 bytes and the largest sampled child RSS reached 41,926,656 bytes. Recording took 312.894 seconds on a busy host. The p95 of 200 indexed warm lookups was 1.664 ms. Browser rendering latency is measured separately.

The candidate wheel shrank from 1,167,837 to 976,662 bytes and the source archive from 1,132,096 to 953,710 bytes. The 0.1.2 wheel was 1,161,601 bytes. XZ storage applies to the bundled local viewer. The authenticated application serves ordinary JS and CSS by expanding requested bundles in memory. The public static demo is unchanged.

### Final paired measurements

Using the same five-sample alternating method below with the final installed 0.1.3 wheel and the installed 0.1.2 release, both fixtures produced matching event details, checkpoints and reconstructed states. The byte representation of the new deltas differs. The host was shared with other tasks.

| Fixture | 0.1.2 median | 0.1.3 median | 0.1.2 p95 | 0.1.3 p95 |
|---|---:|---:|---:|---:|
| Recursion | 2.371 | 2.286 | 3.430 | 3.319 |
| Loop | 3.186 | 2.696 | 5.303 | 3.318 |

Times are in seconds. Median reductions of 3.6% and 15.4% fall short of the proposed 30% goal. The installed wheel's browser test observed 2,510 ms cold and 2,509 ms warm playback, with zero pending frames. Six jumps on the 100,000-event trace took 508 ms as a group. That aggregate cannot establish a per-seek p95.

## Early 0.1.3 candidate

Run `python benchmarks/paired.py OLD_PYTHON NEW_PYTHON` with two installed versions and the development dependencies in the driver environment. The harness alternates the installed CLIs on synthetic standard-mode recordings, discards one warm-up per version and takes five samples each. Times include process startup and storage finalization. A digest compares event sequences, kinds, frame IDs, lines, capture status, checkpoint payloads and reconstructed states. The first candidate compared raw deltas before compact encoding was introduced. It excludes timings. Both fixtures matched across every pair.

Windows 11 build 26300, AMD64, four logical processors, 7.75 GiB RAM, CPython 3.14.3. Timings in seconds. With five samples the nearest-rank p95 is the maximum.

| Fixture | 0.1.2 median | 0.1.3 median | 0.1.2 p95 | 0.1.3 p95 |
|---|---:|---:|---:|---:|
| Recursion | 2.810 | 2.177 | 5.766 | 5.175 |
| Loop | 2.118 | 1.959 | 4.260 | 2.513 |

These observations miss the 30% target. A separate three-sample run with benchmarks/workloads.py showed slower standard recursion on the candidate (1.947 s versus 1.350 s), which prompted the paired rerun. The shared host showed substantial variability. Avoid generalizing these timings to application overhead. The initial standard loop sample used 1,232,896 compact database bytes for 2,405 observations, about 513 bytes per event including fixed overhead. Sampled process tree RSS reached 48,193,536 bytes. The final 100k browser test reported 352 ms across six jumps, with zero pending frames during cold and warm banking playback.

## Phase 2 storage check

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
