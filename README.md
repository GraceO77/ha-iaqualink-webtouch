# iAquaLink WebTouch Bridge

Experimental, independent Home Assistant app. Reads the first WebTouch schedule page for Filter Pump and Clner/Sp3 and publishes seven schedule and connection entities plus five local cleaner preview entities via MQTT discovery. It does not control equipment, edit schedules, or measure RPM. Keep the standard iAquaLink integration installed.

## Install

Requires Home Assistant OS with Supervisor on amd64, the Mosquitto broker app, and MQTT discovery. For local testing copy the `webtouch` directory into `/addons/` on the Home Assistant host and reload the app store. For distribution, add the URL of a reachable Git repository containing this `repository.yaml` to the app store repositories. Do not include credentials in repository URLs. The image builds locally. See [setup and limits](webtouch/DOCS.md).

## Development

```sh
docker build -t webtouch-test webtouch
docker run --rm --network none -v "$PWD/tests:/tests:ro" webtouch-test python -m unittest discover -s /tests -v
```

Keep real account data, broker details and captures out of the repository and reports. This project is not affiliated with Fluidra or Jandy. WebTouch is a vendor UI, not a stable automation API. Changes to its layout may stop reads.
