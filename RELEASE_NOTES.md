## v1.2.0

### Added

- Every proxy host has a sensor **Auth request** with the service that checks its visitors, such as `authelia` or `tinyauth`. Its attributes show locations that are protected differently than the host.
- An **Update** entity tells about a new release of NPMplus. NPMplus itself checks for it on GitHub. The update cannot be installed from Home Assistant.
- The switch of a proxy host has an attribute `access_lists` with the names of its access lists.

### Fixed

- Prepared for the next version of NPMplus, which changes its API. The **nginx problem** and **Server version** sensors and the **Renew certificate** buttons would stop working and streams would lose their names. Settings that NPMplus no longer has are left out of the attributes.
- **Local URL** no longer ends with `:None` for hosts that forward to an upstream. It is unknown for hosts that serve files or nothing.

## v1.1.1

### Fixed

- The login to NPMplus is no longer stored together with the cookies of other integrations. It could be sent to other services on the same hostname, and two NPMplus instances on one hostname logged each other out.
- An unexpected answer, for example the maintenance page of a proxy, no longer removes the devices and entities of all hosts.
- After the password is changed in NPMplus, the integration no longer tries the old one again and again. NPMplus blocked further logins, including yours.
- Renewing a certificate no longer ends with a timeout after 20 seconds.
- Hosts and streams that disappear and come back get their entities back without a restart.
- The names of 404 and redirection hosts follow a change of the domain.
- The address can be changed in **Reconfigure** without blocking the old one, and one NPMplus can no longer be added twice that way.
- An IPv6 address can be entered without brackets.

### Changed

- When adding NPMplus, the integration explains that the account uses two-factor authentication, may not view everything that is needed, or that NPMplus blocks logins after too many failures.
- The texts of the services are translated to Czech.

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
