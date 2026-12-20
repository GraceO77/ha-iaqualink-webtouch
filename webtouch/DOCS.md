# Setup

1. Enable Mosquitto and Home Assistant MQTT discovery. Use only one installation on the broker; discovery IDs are fixed. This app requests the MQTT service from Supervisor and opens no host ports.
2. Set `timezone` to the controller's IANA time zone. The default is Australia/Melbourne. Set `controller_serial` only if needed to select one controller. Never use a WebTouch URL. Polling defaults to 30 minutes; minimum 10. A read opens a WebTouch session and may compete with an existing browser session.
3. Start the app. Open its web UI through Home Assistant ingress over trusted HTTPS. Sign in with iAquaLink, then reload to see status. Enable start on boot after testing. On account expiry, sign in again.
4. Look under MQTT devices for **iAquaLink WebTouch**. Connection and authentication are last-attempt results. Authentication includes controller lookup. Last successful sync, filter and cleaner summaries, cleaner schedule enabled and next nominal start describe page one only. Check connection and timestamp before using them. State messages expire after the polling interval plus four minutes. After an MQTT restart allow up to one poll for states to return.

Only Filter Pump and Clner/Sp3 rows with supported English day labels are understood. Empty, incomplete or unrecognised grids fail closed. Disabled rows remain in the summary but do not count toward the next start. Overlapping windows remain separate. A schedule is not pump telemetry. Next start is calculated at sync time, not a countdown. No write or switch support.

## Privacy and removal

The app stores email and renewal token in `/data/renew.json` with restricted permissions, not the account password. This is persistent storage, not encrypted by this app. Protect backups, the MQTT broker and Home Assistant admin access. Use encrypted backups. Do not forward logs or launch links. To remove, stop and uninstall the app, revoke the vendor session and remove retained discovery configs for `webtouch_bridge` from your broker if needed. No schedule deletion is necessary.
