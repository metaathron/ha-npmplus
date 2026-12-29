"""Constants for the NPMplus integration."""

from __future__ import annotations

DOMAIN = "npmplus"

CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_PORT = 81
DEFAULT_VERIFY_SSL = False
DEFAULT_SCAN_INTERVAL = 60  # seconds
MIN_SCAN_INTERVAL = 15
# NPMplus itself asks GitHub once an hour.
VERSION_CHECK_INTERVAL = 3600

# Thresholds (days) for certificate expiration "soon" counters on the server
# device. These are cumulative: a certificate expiring in 3 days counts
# towards both the 7-day and the 14-day bucket, matching what the sensor
# names ("expiring within N days") actually imply.
CERT_EXPIRY_WARNING_DAYS = 14
CERT_EXPIRY_CRITICAL_DAYS = 7

MANUFACTURER = "NPMplus"

# Device identifiers (sub-identifier appended to the config entry id)
DEVICE_SERVER = "server"
DEVICE_STREAMS = "streams"
DEVICE_DEAD_HOSTS = "dead_hosts"
DEVICE_REDIRECTION_HOSTS = "redirection_hosts"

# Entity id prefixes, kept distinct so other host types (redirection, 404)
# can be added later without colliding with proxy host entities.
PREFIX_PROXY = "proxy"
PREFIX_STREAM = "stream"
PREFIX_DEAD_HOST = "error404"
PREFIX_REDIRECTION_HOST = "redirect"

ATTRIBUTION = "Data provided by NPMplus"

# Services (see services.yaml)
SERVICE_REFRESH = "refresh"
SERVICE_RENEW_CERTIFICATE = "renew_certificate"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_CERTIFICATE_ID = "certificate_id"
