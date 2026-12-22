# iAquaLink WebTouch Bridge

Experimental, independent Home Assistant app. Reads the first WebTouch schedule page for Filter Pump and Clner/Sp3 and publishes eight schedule, pump RPM and connection entities plus five local cleaner preview entities via MQTT discovery. It does not control equipment, edit schedules, or infer cleaner activation from RPM. Keep the standard iAquaLink integration installed.

## Install

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FGraceO77%2Fha-iaqualink-webtouch)

1. Add this repository using the button above or paste `https://github.com/GraceO77/ha-iaqualink-webtouch` into **Settings → Apps → App store → ⋮ → Repositories**. This requires a repository accessible to Supervisor.
2. Install **iAquaLink WebTouch Bridge**. Set the pool time zone and start the app. Use the web UI over HTTPS for token-only storage, or set `username` (email) and `password` in Configuration and restart. Supervisor stores configured passwords in options and potentially backups. [Clear both after first sync](webtouch/DOCS.md#sign-in-options) to use the stored session.
3. Check **Settings → Devices & services → MQTT → iAquaLink WebTouch**. Confirm that the last successful sync is recent before enabling start on boot. Apply future version updates from the app page.

![WebTouch sign-in form, with empty fields](sign-in.png)

## Compatibility and troubleshooting

Tested with an iAquaLink TRi WebTouch layout on an `iaqua` system. Other layouts are unverified. Only the first schedule page is read. **Cleaner preview only** is a local timer, not equipment control.

- Browser launch failed: see the [sandbox notes](webtouch/DOCS.md). Never grant privileged container access to work around this.
- No entities: check Mosquitto, MQTT discovery and the app log. Run only one bridge per broker.
- No schedules: verify sign-in, controller selection and supported English schedule labels. Do not post WebTouch URLs or credentials in issues.

## Requirements

Requires Home Assistant OS with Supervisor on amd64, the Mosquitto broker app, and MQTT discovery. For local testing copy the `webtouch` directory into `/addons/` on the Home Assistant host and reload the app store. For distribution, add the URL of a reachable Git repository containing this `repository.yaml` to the app store repositories. Do not include credentials in repository URLs. The image builds locally. See [setup and limits](webtouch/DOCS.md).

## Migrating a local installation

Back up the existing app and note its options. Install the repository app without starting it. Disable the old watchdog and start on boot, then stop the old copy before starting the new one. Re-enter options and sign in again: the two installations have separate private storage. Verify sync and MQTT entities before retiring the old copy. To roll back, stop and disable the new one first and restore the old settings. Never run both at once.

## Development

```sh
docker build -t webtouch-test webtouch
docker run --rm --network none -v "$PWD/tests:/tests:ro" webtouch-test python -m unittest discover -s /tests -v
```

Licensed under the [MIT License](LICENSE).

Keep real account data, broker details and captures out of the repository and reports. This project is not affiliated with Fluidra or Jandy. WebTouch is a vendor UI, not a stable automation API. Changes to its layout may stop reads.
