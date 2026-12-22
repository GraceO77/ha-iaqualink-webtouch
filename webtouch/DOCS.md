# Setup

1. Enable Mosquitto and Home Assistant MQTT discovery. Use only one installation on the broker; discovery IDs are fixed. This app requests the MQTT service from Supervisor and opens no host ports.
2. Set `timezone` to the controller's IANA time zone. The default is Australia/Melbourne. Set `controller_serial` only if needed to select one controller. Never use a WebTouch URL. Polling defaults to 30 minutes; minimum 10. A read opens a WebTouch session and may compete with an existing browser session.
3. Start the app. Open its web UI through Home Assistant ingress over trusted HTTPS. Sign in with iAquaLink, then reload to see status. Enable start on boot after testing. On account expiry, sign in again.
4. Look under MQTT devices for **iAquaLink WebTouch**. Connection and authentication are last-attempt results. Authentication includes controller lookup. Last successful sync, filter and cleaner summaries, cleaner schedule enabled and next nominal start describe page one only. Check connection and timestamp before using them. State messages expire after the polling interval plus four minutes. After an MQTT restart allow up to one poll for states to return.

Only Filter Pump and Clner/Sp3 rows with supported English day labels are understood. Empty, incomplete or unrecognised grids fail closed. Disabled rows remain in the summary but do not count toward the next start. Overlapping windows remain separate. A schedule is not pump telemetry. Next start is calculated at sync time, not a countdown. No writes to equipment or schedules.

## Filter pump speed

The MQTT sensor samples controller-reported RPM on the TRi Status page at each schedule poll. Check Last successful sync for sample time. This is not continuous telemetry or proof of cleaner activity. Missing or ambiguous readings are unknown, not zero. Repeated samples are published even if the RPM is unchanged.

## Sign-in options

Already signed in? Leave both fields blank. For setup without the web UI, enter your iAquaLink email in `username` and your password in `password` under Configuration, save and restart. Supervisor stores the password in app options and potentially backups; masking is not encryption. Use trusted HTTPS. Never share options or diagnostics containing credentials.

The app attempts one configured login per startup. On failure or a missing field it blocks reads rather than falling back to an earlier account. Correct the options and restart. With options set the web UI is status-only. After a successful sync you can clear **both** fields and restart to use the saved renewal token. Clearing both resumes the last successful account, not a sign-out. The internal headless browser still reads schedules; you need not keep a browser open.

## Cleaner preview only

The switch starts or stops a local timer, **not the cleaner**. ON requests a fresh vendor status read (not RPM or flow). The controller must be online, pool pump on and spa off. A single current filter window, one disabled cleaner row and no active cleaner overlap are required on page one. The duration defaults to 60 minutes (15–240). The timer ends before the next cleaner slot or five minutes before filtration ends, whichever comes first. Less than 15 minutes available blocks a new preview. See Cleaner safety check, Preview remaining and Preview finish.

During a preview, pump status is checked roughly every 30 seconds. Failed checks, lost broker connection, schedule changes or restart cancel the timer. No automatic retry. The regular schedule refresh temporarily disables the preview controls. This is not an interlock: a recurring Clner/Sp3 program could outlive the app or start the pump. There is no physical activation path.

## Browser sandbox

`chromium_sandbox` defaults to true. Some container hosts block Chromium sandbox startup. There is no automatic fallback. If launch fails, keep protection mode on. Setting `chromium_sandbox` to false and restarting explicitly opts into reduced isolation (the behavior of earlier releases). The browser still runs under a separate unprivileged user with a restricted environment. Do not disable host protections. For stronger isolation, leave this setting on and do not use the bridge on incompatible hosts.

## Privacy and removal

Outside Supervisor options, the app stores email and renewal token in `/data/renew.json` with restricted permissions, not the account password. This is persistent storage, not encrypted by this app. Protect backups, the MQTT broker and Home Assistant admin access. Use encrypted backups. Do not forward logs or launch links. To remove, stop and uninstall the app, revoke the vendor session and remove retained discovery configs for `webtouch_bridge` from your broker if needed. No schedule deletion is necessary.
