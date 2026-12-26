## v1.1.0

### Fixed

- Diagnostics no longer contain domain names, stream descriptions and nginx errors. If you attached diagnostics to a public issue, check them.

### Changed

- Added the category shown in the Home Assistant Marketplace.
- **Requires Home Assistant 2026.8 or newer.** Devices are now linked to the NPMplus server in the way Home Assistant requires from 2027.8 on.

### Development

- The installation steps in the README are hidden in the Home Assistant Marketplace.
- Tightened the permissions of the GitHub workflows, pinned the actions they use and added a security policy.
- Added tests of the setup, linting, and unified the test environment with the other integrations.

## v1.0.1

### Fixed

- Home Assistant no longer asks for re-authentication after NPMplus restarts (or a session is revoked on the NPMplus side) while the stored credentials are still valid. A fresh login is now actually performed before the retry, and concurrent requests share a single re-login. Thanks to @mathiaslehmann (#1).

### Changed

- The server counters and the version sensor are now diagnostic entities.
- Brand images follow the Home Assistant specification (`icon.png` 256×256, `icon@2x.png` 512×512, `logo.png` and `logo@2x.png`).
- Releases now include an `npmplus.zip` asset, which HACS installs.
- README documents that the "Renew certificate" button is intentionally unavailable for custom/uploaded certificates.

### Development

- Added unit tests, a GitHub Actions test workflow and Dependabot updates for workflow actions.

## v1.0.0

### Certificate & health visibility

- New `binary_sensor.*_nginx_problem` for proxy, 404 and redirection
  hosts — surfaces NPMplus's own config-load status as a proper
  problem-class sensor (history, alerting), not just a switch attribute.
- New `sensor.proxy_<domain>_certificate_days_remaining` and
  `sensor.npmplus_next_certificate_expiration`.
- New `sensor.npmplus_access_lists_total` and `sensor.npmplus_server_version`.
- Renew-certificate buttons for 404 and redirection hosts, not just proxy hosts.
- Certificate details (domain names, provider, renewable) are now visible
  as attributes on an entity that's always available, so you can see them
  even when the renew button itself is greyed out.

### New services

- `npmplus.refresh` — force an immediate poll.
- `npmplus.renew_certificate` — renew a certificate by ID.

### Fixes

- Reconfigure no longer blocks changing your NPMplus host/IP or port.
- IPv6 hosts, diagnostics redaction, cumulative certificate-expiry
  counters, device name sync, masked passwords, and a few other
  correctness fixes — see the
  [changelog](https://github.com/metaathron/ha-npmplus/blob/v1.0.0/CHANGELOG.md) for the full list.

### Performance

- API requests are now batched concurrently per poll instead of
  sequentially.
- Device/entity cleanup only runs when something actually changed.

## v0.3.1

Typos and user name correction

## v0.3.0

Initial release
