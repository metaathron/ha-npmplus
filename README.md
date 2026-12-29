# NPMplus – Home Assistant Integration

Custom integration for Home Assistant that connects to [NPMplus](https://github.com/ZoeyVid/NPMplus) (a fork of [Nginx Proxy Manager](https://nginxproxymanager.com/)) and exposes proxy hosts, streams, 404 hosts and redirection hosts as devices with switches, sensors and buttons.

## Source project

<https://github.com/ZoeyVid/NPMplus>

---

<!-- ha-marketplace:exclude-start -->
## Installation

Requires Home Assistant 2026.8 or newer.

### Installation via the Home Assistant Marketplace / HACS

1. Open this repository in your Home Assistant. It is added as a custom repository if it is not in the catalog yet:

[![Open this repository in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=metaathron&repository=ha-npmplus&category=integration)

2. Install the integration and restart Home Assistant.
3. Set up the integration using the UI:

[![Add Integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=npmplus)

### Manual Installation

1. Download `npmplus.zip` from the [latest release](https://github.com/metaathron/ha-npmplus/releases/latest).
2. Extract it to `custom_components/npmplus` in the configuration directory of Home Assistant.
3. Restart Home Assistant.
4. Set up the integration using the button above.
<!-- ha-marketplace:exclude-end -->

## Setup

1. Go to Settings → Devices & Services
2. Click "Add Integration"
3. Select NPMplus
4. Enter:
   - Host or IP address of your NPMplus instance
   - Port (admin UI / API, default `81`)
   - Email address and password of an NPMplus user. It must be able to view all kinds of hosts, streams, certificates and access lists, and must not use two-factor authentication; a separate user for Home Assistant is a good idea
   - Whether to verify the SSL certificate (NPMplus commonly runs on a self-signed certificate on port 81 - leave this off unless you have a trusted certificate there)

Connection settings and credentials - including the host/IP itself, e.g. after moving your NPMplus instance to a new server - can be changed later from the integration's **Reconfigure** option, and the polling interval from its **Options**, without needing to remove and re-add the integration.

---

## Devices & Entities

### Proxy hosts

One device per proxy host (named after its primary domain), with:

- `switch.proxy_<domain>_enabled` - enable/disable the host. Attributes: `domain_names`, `forward_scheme`, `forward_host`, `forward_port`, `ssl_forced`, `hsts_enabled`, `allow_websocket_upgrade`, `http2_support`, `block_exploits`, `caching_enabled`, `access_list_id`, `access_lists` (names), `certificate_id`, `nginx_online`, `nginx_error`
- `binary_sensor.proxy_<domain>_ssl_enabled` - whether a certificate is assigned
- `binary_sensor.proxy_<domain>_force_https` - whether HTTPS is forced
- `binary_sensor.proxy_<domain>_nginx_problem` - **on** when nginx failed to load this host's config (`device_class: problem`); the `nginx_error` attribute has the detail
- `sensor.proxy_<domain>_certificate_expiration` - certificate expiration timestamp (attribute: `certificate_id`)
- `sensor.proxy_<domain>_certificate_days_remaining` - days until the certificate expires (negative if already expired)
- `sensor.proxy_<domain>_public_url` / `sensor.proxy_<domain>_local_url` - the state is the URL itself, so it can be used directly in automations or clickable Lovelace cards
- `sensor.proxy_<domain>_auth_request` - the service selected in **Auth Request**, such as `authelia`, `authentik`, `tinyauth`, `voidauth`, `oauth2proxy` or `anubis`, otherwise `none`. Attributes: `upstream` (address of the service, if it is set for the host) and `differing_locations` (enabled locations with another setting than the host). An `auth_request` written by hand in the advanced config is not recognized
- `button.proxy_<domain>_renew_certificate` - force-renew the assigned certificate. Automatically unavailable for custom/uploaded certificates, which can't be renewed through the API

### Streams

One shared "Streams" device, with `switch.stream_port_<port>_enabled` per stream. Attributes: `incoming_port`, `destination_address`, `destination_port`, `protocol`, `ssl`, `description`, `certificate_id`. If a stream has an NPMplus description set, it's used as the entity's friendly name.

### 404 hosts

One shared "404 Hosts" device, with per host:

- `switch.error404_<domain>_enabled` - attributes: `domain_names`, `ssl_forced`, `hsts_enabled`, `hsts_subdomains`, `http2_support`, `http3_support`, `certificate_id`, `nginx_online`, `nginx_error`
- `binary_sensor.error404_<domain>_nginx_problem` - same semantics as the proxy host version above
- `button.error404_<domain>_renew_certificate` - force-renew the assigned certificate

### Redirection hosts

One shared "Redirection Hosts" device, with per host:

- `switch.redirect_<domain>_enabled` - attributes: `domain_names`, `forward_domain_name`, `forward_scheme`, `forward_http_code`, `preserve_path`, `ssl_forced`, `block_exploits`, `hsts_enabled`, `hsts_subdomains`, `http2_support`, `http3_support`, `certificate_id`, `nginx_online`, `nginx_error`
- `binary_sensor.redirect_<domain>_nginx_problem` - same semantics as the proxy host version above
- `button.redirect_<domain>_renew_certificate` - force-renew the assigned certificate

### NPMplus server overview

One "NPMplus" device with aggregated counters and server info:

- Proxy hosts: total / enabled / disabled
- Streams: total / enabled / disabled
- 404 hosts: total / enabled / disabled
- Redirection hosts: total / enabled / disabled
- Access lists: total
- Certificates: expiring within 14 days, expiring within 7 days, already expired (cumulative - a certificate expiring in 5 days counts towards both the 7-day and 14-day sensor)
- `sensor.npmplus_next_certificate_expiration` - earliest upcoming certificate expiration across the whole server
- `sensor.npmplus_server_version` - best-effort NPMplus version, if the backend reports it (may be `unknown` on some setups)
- `update.npmplus` - whether a new release of NPMplus is available. NPMplus itself compares its version with the latest release on GitHub, the integration asks it once an hour. The update has to be installed in Docker

---

## Services

- `npmplus.refresh` - force an immediate poll, optionally scoped to one configured instance (`config_entry_id`); refreshes all configured instances if omitted.
- `npmplus.renew_certificate` - force-renew a certificate by numeric ID (`certificate_id`) on a given instance (`config_entry_id`). The ID is available as the `certificate_id` attribute on any proxy/404/redirection host switch, or on the certificate expiration sensor.

---

## Features

- Dynamic device/entity creation and removal - hosts and streams added or removed in NPMplus are automatically reflected in Home Assistant without a restart.
- Full configuration and reconfiguration from the UI, including credentials, SSL verification, host/port and polling interval.
- Diagnostics download support (Settings → Devices & Services → NPMplus → Download diagnostics), with credentials and internal addresses redacted.

## Notes

- NPMplus does not track real upstream reachability for a proxy host, so this integration does not expose an online/offline sensor for hosts - the `enabled`/`disabled` switch state is the source of truth on the NPMplus side. The `nginx_online`/`nginx_error` fields NPMplus reports (whether nginx itself could load the host's config) are exposed both as switch attributes and as a dedicated `nginx_problem` problem-class binary sensor per host.
- The "Renew certificate" button is intentionally unavailable for certificates with `certificate_provider: other` (custom/uploaded certificates), because NPMplus cannot renew them via ACME. Certificate metadata (provider, domain names, expiration) stays visible as attributes on the always-available certificate expiration sensor (proxy hosts) or the `enabled` switch (404 / redirection hosts).
- The server counters and the version sensor are diagnostic entities (shown under "Diagnostic" on the device page).
- Certificate "expiring soon" counters on the server device are cumulative by design: a certificate expiring in 5 days is counted in both the "within 7 days" and "within 14 days" sensors.

---

## Support

If you find this integration useful, you can support the development:

[![Buy Me a Coffee](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://buymeacoffee.com/metaathron)

---

## License

This project is licensed under the MIT License.

Copyright (c) 2026 [metaathron](https://github.com/metaathron/)

You are free to use, modify, and distribute this software in accordance with the MIT License.

If you find this project useful, attribution and a link back to the original repository are appreciated:
<https://github.com/metaathron/ha-npmplus>
