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
