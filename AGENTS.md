# amneziavpn-bench

- Keep the source, SQLite database and reports on the host. Deploy only runner
  code and public test definitions to a separate macOS guest over SSH.
- Never switch the host's Bowel routes, start a VPN on the host, or handle
  subscription keys. Use the official guest client for location selection.
- Keep all raw measurements, endpoint addresses and credentials out of Git.
- Use `mise tasks ls` and `mise run test`. Tests and demonstrations must work
  offline, without a VM, a subscription or external requests.
- The user approved a Conventional Commit and push to the private GitHub
  repository after each completed and verified milestone.
