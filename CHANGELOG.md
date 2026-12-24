# Changelog

## 1.0.1

### Fixed

- Home Assistant no longer asks for re-authentication after NPMplus restarts (or a session is revoked on the NPMplus side) while the stored credentials are still valid. When the server rejects a token, a fresh login is now actually performed before the retry (concurrent requests share a single re-login). Thanks to @mathiaslehmann (#1).

### Changed

- The server counters and the version sensor are now diagnostic entities.
- Added unit tests (`tests/`) for the API client and helper functions.
- Brand images follow the Home Assistant specification: square `icon.png` (256×256) and `icon@2x.png` (512×512), `logo.png` and `logo@2x.png` with the shortest side of 256 and 512 px.
- Releases now include an `npmplus.zip` asset, which HACS installs (`zip_release` in `hacs.json`).

## 1.0.0

### Fixed

- **manifest.json** no longer points at the `your-github-username` placeholder for `documentation`/`issue_tracker` - both now point at `metaathron/ha-npmplus`.
- **Reconfigure** no longer aborts when you change the host/IP or port. Previously, `_abort_if_unique_id_mismatch()` would block exactly the scenario the flow exists for (e.g. moving NPMplus to a new server) even though the README already documented it as supported. The config entry's internal `unique_id` is simply left alone on reconfigure now; it has no effect on entity identity.
- **Diagnostics** now redact stream data the same way proxy/404/redirection hosts already were (`forward_host` etc. were previously leaking in the "streams" section of a diagnostics download).
- **IPv6 hosts** entered as `[2001:db8::1]` or `[2001:db8::1]:81` are no longer mangled by the host-normalization logic in the config flow.
- Switch `async_turn_on`/`async_turn_off` now catch `NPMplusApiError` and raise `HomeAssistantError`, instead of surfacing a raw traceback to the UI when the API call fails.
- Certificate expiration counters (`certificates_expiring_14d` / `certificates_expiring_7d`) on the server device are now cumulative, matching what the sensor names say. Previously the buckets were mutually exclusive, so "expiring within 14 days" only counted certificates 8-14 days out.
- Proxy host **device names** now stay in sync if a host's primary domain changes in NPMplus (unless you've manually renamed the device yourself in Home Assistant).
- Password fields in the config flow (initial setup, reconfigure, reauth) are now masked instead of shown in plain text.
- Entity IDs for proxy/404/redirection hosts no longer silently collide when two different domains slugify to the same string (e.g. `a.example.com` and `a_example.com`); the numeric host id is appended whenever that happens.
- Entity names for 404/redirection hosts now include the domain (e.g. "example.com enabled", "example.com nginx problem", "example.com renew certificate"). All three entity types per host live on one shared device ("404 Hosts" / "Redirection Hosts"), so the domain in the name is what tells them apart.
- `sensor.npmplus_server_version` correctly parses NPMplus's version format (a single string, e.g. `2026-07-24-r1-a30a954-2.15.1`) as well as upstream nginx-proxy-manager's format (a `{major, minor, revision}` object).

### Changed

- The API client now issues its per-poll read requests concurrently (`asyncio.gather`) instead of sequentially, guarded by an internal lock so a token refresh triggered mid-batch only happens once.
- Device/entity pruning (removing stale devices when a host disappears from NPMplus) now only runs when the *set* of hosts actually changed, instead of on every single poll.
- Coordinator/platform code now uses `entry.runtime_data` instead of `hass.data[DOMAIN][entry.entry_id]`, following current Home Assistant integration conventions.
- `SensorStateClass.MEASUREMENT` is used instead of the raw string `"measurement"`.
- Certificate metadata (domain names, provider, whether it's renewable) is exposed as attributes on whichever entity for that host type is reliably available, so the information doesn't disappear exactly when it's most useful (Home Assistant clears all attributes on an `unavailable` entity, which the renew button often is): `sensor.proxy_<domain>_certificate_expiration` for proxy hosts, and `switch.error404_<domain>_enabled` / `switch.redirect_<domain>_enabled` for 404/redirection hosts (no extra per-host sensor added there, to keep the shared device from getting more cluttered).

### Added

- `binary_sensor.*_nginx_problem` (device_class `problem`) for proxy, 404 and redirection hosts, based on the `nginx_online`/`nginx_error` fields NPMplus already reports - previously only available as a switch attribute, with no history or alerting support.
- `sensor.proxy_<domain>_certificate_days_remaining` - days until certificate expiration (negative if expired).
- `sensor.npmplus_next_certificate_expiration` - earliest upcoming certificate expiration across the whole server.
- `sensor.npmplus_access_lists_total` - count of configured access lists.
- `sensor.npmplus_server_version` - best-effort NPMplus version string.
- `button.error404_<domain>_renew_certificate` and `button.redirect_<domain>_renew_certificate` - renew buttons for 404 and redirection hosts (previously only proxy hosts had one, even though the same data was already available).
- Services `npmplus.refresh` and `npmplus.renew_certificate`.
- Certificate attributes (`certificate_id`, `certificate_domain_names`, `certificate_provider`, `certificate_renewable`) on `sensor.proxy_<domain>_certificate_expiration` and on the 404/redirection host `switch.*_enabled` entities, so you can see what a renew button would act on - and why it might be unavailable (a `certificate_provider` of `other` means a custom/uploaded cert with no ACME account behind it) - without relying on the button itself, which loses its own attributes whenever it's unavailable.
- `hide_default_branch` in `hacs.json`.

### Not changed in this release (by design)

- No test suite or CI linting yet.
- Entity `unique_id`s are still derived from the config entry's internal `entry_id`, not from a host-derived key. This is a common, valid pattern for `local_polling` integrations without a native stable "device" identifier, and changing it would not actually fix anything: Home Assistant deletes all entities/devices tied to a config entry when that entry is removed, regardless of what their `unique_id` contains, so it wouldn't survive a remove-and-re-add either way.

### Upgrade notes

No entity `unique_id`s or `entity_id`s change in this release (aside from the collision-safe suffix described above, which only applies if you happen to have two hosts whose domains slugify identically). Existing automations, dashboards and history are unaffected. A handful of entities on the 404 Hosts / Redirection Hosts device will show a different *friendly name* (domain now included) after upgrading.
