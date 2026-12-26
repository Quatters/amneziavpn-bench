# amneziavpn-bench

[Vladivostok · 67 locations](https://quatters.github.io/amneziavpn-bench/) ·
[Eight-round follow-up](https://quatters.github.io/amneziavpn-bench/followup.html) ·
[MIT license](LICENSE)

Compare Amnezia Premium locations from your network using AmneziaWG. Measure
HTTPS availability and response times, ICMP latency and variation, and visible
routes. The host keeps the code, database and dashboards. A dedicated macOS VM
runs probes. Enter a subscription key only in the official guest app.

This is an independent experiment. Results depend on the ISP, time, route and
exit assignment. For web use, compare successful responses first, then TTFB for
the same service. A low ping to an unrelated anycast target can be misleading.

## Start here

- **Explore offline:** Python 3.9+ and `mise` are enough. Run `mise run demo`
  and open `reports/demo.html`. Without mise, use `python3 -m bench.report --demo`
  and `python3 -m unittest discover -s tests -v`. No subscription needed.
- **Measure:** the supported setup is a Mac and a separate macOS VirtualMac
  with SSH access, DHCP and bridged networking. UTM on Apple Silicon was used
  for the original run. The optional UI helper requires Swift and Vision on
  the host. Manual selection needs neither. A Premium device slot is required.
- **Share:** `mise run site` builds a separate static site. Never publish
  `reports/`, the SQLite database, SSH settings or guest JSON files.

### Set your starting city

Copy `origin.example.json` to `origin.local.json` in the project root and
replace `city`, `lat` and `lon` with your city's approximate center in decimal
degrees. West and south are negative. Run `mise run plan`. Without this file
the list is alphabetical and the local dashboard omits distances. Coordinates
are kept on the host. Use one workspace and a fresh guest outbox per study;
changing the origin changes all displayed distances, including older rounds.

If your guest alias or adapters differ, add an ignored `mise.local.toml`:

```toml
[env]
BENCH_VM = "my-lab"
BENCH_HOST_NIC = "en0"
BENCH_GUEST_NIC = "en0"
```

For a new SSH alias put the corresponding `Host` entry in `~/.ssh/config`.
Use a dedicated guest account, verify the host key and confirm passwordless
SSH before deployment. Do not copy your private SSH key into the guest.

## Offline tasks

Use Python 3.9+ and mise. The project has no third-party Python dependencies.

```sh
mise run plan        # order the queue by great-circle distance
mise run test        # run offline tests
mise run demo        # generate reports/demo.html using synthetic data
mise run dashboard   # import data/inbox/*.json and build reports/index.html
```

`bench/locations.csv` follows the English Premium selector in AmneziaVPN
5.1.1.10 on 2026-12-26 (67 entries). The [Premium FAQ](https://docs.amnezia.org/faq/)
listed 61, including Taiwan, Croatia, Ecuador, Costa Rica and Bolivia, which
were absent in this client. Availability can change. Reference cities are
scheduling estimates. `US-LA` and `US-NY` refer to USA West and USA East.
The two plain `USA` rows have no city: `US-A` and `US-B` refer only to their
order in the region-sorted USA search. This order may change between sessions.

Completed rounds are immutable JSON files. Importing the same file twice is
safe. The SQLite database is local to the host and can be rebuilt from the
inbox. Keep separate backups of `data/`; Git ignores measurements and reports.
The demo never writes to the inbox or database.

## Manual guest pilot

1. Use a dedicated Apple Virtualization macOS guest in UTM. Bridge its adapter
   to the physical interface and check that the guest uses the home router.
   Verify its public IP against an independent direct connection on the same
   network. Confirm that the guest VPN connection does not traverse host Bowel.
2. Enable Remote Login for the test user. Set up a host SSH alias `awg-lab`
   (or set `BENCH_VM` to another alias), verify the host key out of band and
   use public-key authentication. The host needs `rsync` and `ssh`. The guest
   needs Python 3.9+ on the noninteractive SSH path and macOS `rsync`, `curl`,
   `route` and `traceroute`. Setup verifies prerequisites; it installs no system
   packages. If macOS has only an Xcode Python stub, use the portable setup below
   before running `status`.
3. From the host, with the guest VPN off:

   ```sh
   mise run status
   mise run setup
   mise run deploy
   mise run benchmark DIRECT --rounds 2 --trace
   ```

4. In the guest, select AmneziaWG in the official AmneziaVPN client, disable
   split tunneling and select one location. Use the corresponding queue ID:

   ```sh
   mise run benchmark KR --rounds 2 --trace
   ```

5. Open `reports/index.html`. The report includes local route addresses.
   `reports/locations.csv` and `reports/services.csv` contain aggregate results
   without IP addresses. Timing and variation columns use milliseconds.
   Runs automatically collect completed rounds when
   the SSH command returns. After a lost connection, use `mise run collect`.
   Repeating collection is safe. Collect before deleting or reverting the VM.

`reports/pilot.html`, `pilot.csv` and `pilot-services.csv` use the earliest
two rounds with ICMP data for each location and observed country. Locations
with just one qualifying round are omitted. Compare candidates there before
running longer checks. `index.html` includes all history and a breakdown by
invocation, also exported as `sessions.csv`. A session's span counts seconds
between the first and last recorded round starts. A dropped SSH session or
failed exit check can shorten a run. Missing rounds do not count as successes.

Click a column header or focus it and press Enter or Space to sort. Repeating
the action reverses the order in that table. Ratios use the success rate;
times use their unrounded values. Missing values and incomplete service
matrix cells stay last. Sorting runs offline inside each HTML file.

Repeat the two-round pilot for other locations, then run, for example,
`mise run benchmark KR --rounds 8 --trace` on a finalist without changing
the connection mid-run. Choose an ID from `mise run plan` and verify the
name in the guest. One invocation measures one location.

`reports/followup.html`, `followup.csv` and `followup-services.csv` compare
the first eight rounds of the earliest qualifying session started after the
two pilot rounds for each location and exit country. Short runs stay in the
full history. Compare TCP connection time to the actual services alongside
ICMP RTT to a separate anycast address. The two paths can differ substantially.

### Publish a sanitized snapshot

Run `mise run site` after collecting at least two completed rounds for one
location and exit country. The export reads `data/inbox/` into memory and
writes only aggregate HTML and CSV files plus `.nojekyll` to ignored `site/`.
It omits route data, IPs, run timestamps, session IDs, distances, coordinates
and your local city. To disclose a broad city explicitly, use
`mise run site --city Tokyo`. The direct baseline can still reveal a country.
Treat even aggregated results as potentially identifying.

Review `site/index.html` and the CSV files before publication. For GitHub
Pages, publish only the contents of `site/` at the root of a separate
`gh-pages` branch, then select that branch and `/` in Settings → Pages.
No project task uploads files or changes repository visibility.

### Portable Python for a fresh Apple Silicon guest

On an Apple Silicon host with `uv`, prepare a clean standalone distribution
outside the repository. Use only a trusted, freshly downloaded runtime: the
entire directory will be copied into the guest. Never point this variable at
a home directory, system prefix or environment with private dependencies.

```sh
runtime=$(mktemp -d)
uv python install 3.15.3 --no-bin --install-dir "$runtime"
BENCH_PYTHON_DIR="$runtime/cpython-3.15.3-macos-aarch64-none" mise run setup
```

Guest tasks prefer `~/amneziavpn-bench/.runtime/bin` over the system PATH.
The host can use its existing interpreter. The ordinary `deploy` task does
not copy this runtime again.

### Network isolation

The guest can report `en0` even when UTM Shared Network sends requests through
the host's VPN. In a pilot, switching from Shared to Bridged changed the guest's
apparent exit country while the guest interface stayed the same.
`status` and `benchmark` now compare the DHCP router reported by `ipconfig`
on both Macs. Both interfaces default to `en0`; set `BENCH_HOST_NIC` or
`BENCH_GUEST_NIC` for a different physical adapter. A missing or different
router stops the test. This check assumes DHCP and a single LAN. A matching
router alone cannot prove the route. Check UTM mode and the exit before taking a
baseline. When changing adapters, update `HostName` in the host SSH alias and
verify the same pinned guest key. Keep SSH host key checking enabled.

For a guest whose DHCP address changes at boot, the guest's LocalHostName
with `.local` appended can be used as the SSH `HostName` on the same LAN.
Verify the host key before switching. A separate `HostKeyAlias` keeps the
trusted identity stable across address changes.

### Optional single-location selection

On the host, `mise run labels` builds a local Swift/Vision helper. Set
`BENCH_UTM_ID` to the dedicated VM's UUID. Keep the English client centered
at its default size on a Retina display, foreground, signed in, on the main
page with Premium, AmneziaWG and split tunneling disabled. Keep the guest
desktop private and unused while selecting. UTM temporarily captures its
screen, then the helper reads only the central crop and removes the files.

`mise run select JP` checks the bridged adapter against the SSH guest, then
uses UTM input to disconnect if necessary, select Japan by its English label
and connect once. It does not retry or manage subscriptions. Inspect the
client after any stop: it may be disconnected. Select duplicate USA entries
manually. No direct provider API calls are used. Avoid frequent switching
and stop on any provider warning; the FAQ gives no safe automation rate.

`mise run benchmark JP --rounds 2 --trace` remains a separate operation.
The supplied ID is a label. Verify the selected name in the client and
check the observed exit separately. Keep SSH reachable on the LAN.

## Reading the pilot

- Each round starts fresh IPv4 HTTPS requests to ten fixed public targets.
  GHCR and Gemini discovery use GET with a 1 MiB cap because HEAD can return
  405 or 404. Other services use HEAD. The report separates the two methods.
  Expected status codes are defined in `bench/guest.py`. No redirects are
  followed. A HEAD response cannot establish streaming, image pull or AI account
  access. A 403 or 429 counts as an unexpected response, distinct from a timeout.
- The raw files record resolver time, TCP and TLS phases and time to first byte
  including the resolver call. The dashboard groups timings by the selected
  location, observed exit country and service. Failures count toward the rate;
  only expected responses contribute to median and nearest-rank p95.
- Rounds are sequential with a 30-second pause between rounds. Use the same
  round count and comparable time windows across locations. Refresh the direct
  baseline after a network change. Cloudflare's trace endpoint supplies the
  observed IPv4 address and country before and after each round.
- The runner checks `en*` for DIRECT and `utun*` for VPN targets and pins each
  resolved IPv4 address. A route mismatch or exit change aborts the round.
  These checks cannot guarantee isolation during a routing race, identify the
  VPN protocol or detect every upstream proxy. Verify isolation before use.
- Each round includes 15 ICMP echo requests to 1.1.1.1. This anycast address
  measures the path through each exit to its local Cloudflare edge. The report
  shows median RTT, p95 from 20 replies and the median absolute difference
  between successive replies within rounds. ICMP filtering can mimic loss.
- `--trace` runs a numeric traceroute to GitHub and, on VPN, looks for one
  public `/32` exception routed directly via the physical default gateway.
  If unique, this is traced and labeled **possible VPN ingress**. A route alone
  cannot prove server ownership. Neither probe reconstructs the tunnel interior.
  Direct and tunneled paths may terminate at different IPs. Hidden hops and
  timeouts do not establish loss. TTL-limited replies can take asymmetric paths.
