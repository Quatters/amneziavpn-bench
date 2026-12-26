# amneziavpn-bench

Compare AmneziaVPN Premium locations from Vladivostok. The Mac holds the code,
measurements and dashboard. A separate macOS VM runs network tests. Keep the
subscription key inside the official guest app.

## Offline tasks

Use Python 3.9+ and mise. The project has no third-party Python dependencies.

```sh
mise run plan        # order the queue by great-circle distance
mise run test        # run offline tests
mise run demo        # generate reports/demo.html using synthetic data
mise run dashboard   # import data/inbox/*.json and build reports/index.html
```

The [Premium FAQ](https://docs.amnezia.org/faq/) lists the locations. Reference
cities in `bench/locations.csv` are estimates for scheduling. Actual routes,
exit countries and the locations available in the app can differ.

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
   `route` and `traceroute`. Setup verifies prerequisites; it installs no packages.
3. From the host, with the guest VPN off:

   ```sh
   mise run status
   mise run setup
   mise run deploy
   mise run benchmark DIRECT --trace
   ```

4. In the guest, select AmneziaWG in the official AmneziaVPN client, disable
   split tunneling and select one location. Use the corresponding queue ID:

   ```sh
   mise run benchmark KR --rounds 20 --trace
   ```

5. Open `reports/index.html`. Runs automatically collect completed rounds when
   the SSH command returns. After a lost connection, use `mise run collect`.
   Repeating collection is safe. Collect before deleting or reverting the VM.

The location ID is a manual label. No provider API, subscription management,
location switching or authentication to test services is automated. Keep SSH
reachable on the local network; stop if the provider reports a restriction.

## Reading the pilot

- Each round starts fresh IPv4 HTTPS HEAD requests to ten fixed public targets.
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
- `--trace` runs one numeric traceroute to GitHub per session. The direct and
  tunneled paths may terminate at different IPs. Hidden hops and timeouts do
  not establish loss. The route to the VPN ingress is not measured here.
