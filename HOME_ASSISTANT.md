# Grafana Kiosk + Home Assistant

This fork adds an HTTP control API to grafana-kiosk and a Home Assistant
integration (`custom_components/grafana_kiosk`) that uses it. One
grafana-kiosk process drives every display on a Pi, so each Pi is one device
in Home Assistant.

The original command-line and config options behave as before. None of this
is active until you add a `control:` or `displays:` section to the config.

## What you get in Home Assistant

For a Pi named "Office A" with displays `left` and `right`:

| Entity | What it does |
| --- | --- |
| `select.office_a_left_preset` | Shows the active preset and switches to another one. It is `unknown` while a custom URL is on screen. |
| `text.office_a_left_url` | The URL requested for the display. Set it to show any URL. The attributes hold the full `url` and the `current_url` Chromium reports, which follows playlist rotation. |
| `switch.office_a_left_<preset>` | One per display and preset. It is on while that preset is showing, and turning it on switches to it. Use these for Stream Deck keys. Turning one off does nothing, because a display always shows something. |
| `button.office_a_flash_displays` | Flashes both displays with the default color from the integration options. |
| `button.office_a_flash_left` | Flashes one display. |
| `button.office_a_reload_left` | Reloads the page on one display. |
| `media_player.office_a` | Plays audio on the Pi's speakers. It works with `tts.speak` and Chime TTS. |

The same entities exist for `right`. Display entities show as unavailable
while that display's browser is restarting.

The integration also adds two services. Both accept several devices, so one
call can cover all three offices.

- `grafana_kiosk.show` takes `device_id`, an optional `display` (id or name;
  leave it out for all displays), and either `preset` or `url`. Use it with a
  Grafana alert's `dashboardURL`, which can be longer than the 255-character
  limit on the text entity.
- `grafana_kiosk.flash` takes `device_id`, an optional `display`, `color` as
  `[r, g, b]`, `count` and `period_ms`.

The flash is a click-through color overlay that pulses over the dashboard.
If the display switches dashboards during a flash, the overlay is put back
for the pulses that are left, so "flash, then switch" works in either order.

## Prerequisites

Install the following services on the Pi .
``` 
sudo apt install unclutter
sudo apt install rng-tools
```

## Setting up a Pi

1. Install the binary. Build it with
```GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o grafana-kiosk ./pkg/cmd/grafana-kiosk```
(or use the prebuilt grafana-kiosk-linux-arm64), then copy it to
```/usr/bin/grafana-kiosk```.
Check the file permissions after you copy it ```ls -l /usr/bin/grafana-kiosk```. Ensure that there are execute permissions. Id not then run ```sudo chmod 755 /usr/bin/grafana-kiosk```.

3. Install a player for alerts: ```sudo apt install mpv```. A Pi 5 has no
headphone jack, so audio goes to the HDMI displays' speakers or to a USB
speaker. Choose the output with ```wpctl status``` and
```wpctl set-default <id>``` as the desktop user.

4. Write the config. Start from
```examples/home-assistant/config.yaml```
and save it as ```/etc/grafana-kiosk/config.yaml```. You will likely have to create the directory using ```sudo mkdir /etc/grafana-kiosk``` first. Define your login method. If set to ```apikey``` ensure that you set:
```
goauth:
  auto-login: true
apikey: 
  apikey: "put key here"
```
You can remove username and password from ```target:``` if using an apikey.
Set control.token to a long random value, for example from ```openssl rand -hex 24```. This token will be the apikey that HA uses to connect to the grafana-kiosk instance.
You can also define preset urls here. Presets can be
shared by all displays (top-level presets:) or belong to one display
(```displays[].presets```). Ensure you replace the example urls with valid ones or the service will fail to run.

4. Run it as a service. Copy ```scripts/grafana-kiosk-ha.service``` to
```/etc/systemd/system/```. Ensure that the service script includes a reference to the /etc/grafana-kiosk/config.yaml that was setup in the previous step. It should be an argument to the ```ExecStart=``` as ```-c /etc/grafana-kiosk/config.yaml```. This is also where you will need to configure the default URL, the login method and api key.
Adjust the user and UID if yours isn't pi/1000 and edit ```Environment="XAUTHORITY=/home/pi/.Xauthority"``` to match your user home dir.
Then run ```sudo systemctl enable --now grafana-kiosk-ha```.


5. Optional: auto-discovery. Copy ```scripts/grafana-kiosk.avahi.service```
to ```/etc/avahi/services/grafana-kiosk.service```. Home Assistant then finds
the Pi on its own and only asks for the token.


Each display is placed with window-position, exactly as in upstream
grafana-kiosk. If both windows open on the same screen, the session is
probably running under Wayland, which ignores window positions. Switch it to
X11 with ```sudo raspi-config``` → Advanced Options → Wayland → X11.

Check the API from another machine:

```curl -H "Authorization: Bearer $TOKEN" http://office-a.local:8099/api/status```

## Setting up Home Assistant

1. Install the integration. In HACS, add this repository as a custom
   repository of type Integration. Or copy `custom_components/grafana_kiosk`
   into your config directory. Then restart Home Assistant.
2. Add the integration: Settings → Devices & services. Discovered Pis appear
   there and ask for the token. Otherwise, choose Add integration →
   Grafana Kiosk and enter the host, port 8099 and the token.
3. Optional: under the integration's **Configure** button, set the color,
   pulse count and pulse length the flash buttons use.

When you change presets or displays in a Pi's config and restart the kiosk,
Home Assistant notices and creates or removes the matching entities
automatically.

### Stream Deck

With a Home Assistant Stream Deck plugin, map one key to each preset switch,
for example `switch.office_a_left_noc`, using the action `switch.turn_on`.
The key shows on or off, so a page of keys for one display works like a set
of radio buttons that shows which preset is up. If your plugin displays
entity state as text, a key bound to `select.office_a_left_preset` shows the
current preset name.

### Grafana alert → chime, flash, switch dashboard

[`examples/home-assistant/grafana-alert-automation.yaml`](examples/home-assistant/grafana-alert-automation.yaml)
is a complete automation. It is triggered by a Grafana webhook contact point
and does the following:

1. Flashes every display red.
2. Switches each office's right display to the alert's `dashboardURL`.
3. Plays a chime and the alert text through Chime TTS on all three Pis.
4. After 10 minutes, switches the right displays back to the presets they
   showed before.

## Control API

All `/api/*` calls need `Authorization: Bearer <control.token>`.

| Method and path | Body | Notes |
| --- | --- | --- |
| `GET /healthz` | | No authentication. |
| `GET /api/status` | | Device, displays, presets and audio state. |
| `POST /api/displays/{id}/navigate` | `{"preset": "NOC"}` or `{"url": "...", "kiosk": true}` | With `kiosk` (the default), the configured kiosk parameters are added to the URL. |
| `POST /api/displays/{id}/reload` | `{}` | |
| `POST /api/flash` | `{"color": "#ff0000", "count": 5, "period_ms": 800}` | Flashes all displays. Every field is optional. |
| `POST /api/displays/{id}/flash` | same as above | Flashes one display. |
| `POST /api/audio/play` | `{"url": "http://...", "volume": 0.6}` | Stops anything already playing first. |
| `POST /api/audio/stop` | `{}` | |
| `POST /api/audio/volume` | `{"volume": 0.5, "muted": false}` | Takes effect from the next play. |

The active preset follows what the kiosk was told to show. Switching to a
preset sets it. Switching to a URL that matches a preset's path, and every
query parameter the preset sets, also sets it. Any other URL clears it.
Playlist rotation and redirects don't change it.

## Known limitations

- Volume and mute apply from the next sound played, not to one that is
  already playing. Chime TTS sets the volume before it plays, so this doesn't
  affect it.
- The API is plain HTTP protected by a token. Keep it on the office LAN or
  VLAN.
- Chromium's HTTPS-first mode is turned off only when a display *starts* on
  an `http://` URL. Keep all presets on the same scheme as the startup URL.

## Development and tests

```sh
go test ./pkg/...                                  # Go unit tests
pip install pytest-homeassistant-custom-component
pytest                                             # HA tests (mocked)

# Live end-to-end test: a real kiosk with headless Chrome, driven from HA
python3 -m http.server 8765 -d testdata/e2e/site &
SDL_AUDIODRIVER=dummy grafana-kiosk -c testdata/e2e/config.yaml &   # needs ffplay
KIOSK_E2E=127.0.0.1:8099:testtoken pytest
```
