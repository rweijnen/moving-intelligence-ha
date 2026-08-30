# Moving Intelligence for Home Assistant

A comprehensive Home Assistant integration for [Moving Intelligence](https://movingintelligence.com/) vehicle tracking and security devices (Mi50, MiBlock).

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rweijnen&repository=moving-intelligence-ha&category=integration)

## Features

- 🚗 **Live GPS tracking** — current position with address resolution, pushed in real-time over WebSocket (no polling lag)
- ⚡ **Speed sensor** — current vehicle speed
- 🔋 **Battery monitoring** — vehicle battery voltage
- 🛣️ **Journey recording** — store completed journeys with full waypoints, distance, max/avg speed (much more than the official app shows!)
- 🔧 **Engine state** — binary sensor for engine on/off
- 🚓 **Immobilizer control** — block/unblock the engine via switch entity
- 📡 **Jamming detection** — alert when GPS/GSM signal is jammed
- 🔔 **Alarm count** — number of unread alarm messages
- 🎯 **Events** — `mi_home_journey_completed` for automations

## Installation (HACS)

The fastest way: click the button above to open the repository directly in your Home Assistant HACS.

Or manually:

1. Add this repo as a custom repository in HACS:
   - HACS → Integrations → ⋮ → Custom repositories
   - URL: `https://github.com/rweijnen/moving-intelligence-ha`
   - Category: Integration
2. Install "Moving Intelligence"
3. Restart Home Assistant
4. Settings → Devices & Services → Add Integration → Moving Intelligence
5. Enter your Moving Intelligence email + password

## Configuration

Required:
- **Email** — your Moving Intelligence account email
- **Password** — your Moving Intelligence account password

Optional:
- **API key** — for stable access to a subset of endpoints. Request at `aftersales@movingintelligence.nl` (not required; integration works fully without it).

### Options

After installation, you can configure:
- **Update interval** — how often to poll for updates (30–300 seconds, default 60)
- **Maximum stored journeys** — how many journeys to keep per vehicle (10–1000, default 100)

## Entities

For each vehicle on your account:

| Entity | Type | Description |
|--------|------|-------------|
| `device_tracker.<licence>_location` | device_tracker | GPS position, address, accuracy |
| `sensor.<licence>_speed` | sensor | Current speed (km/h) |
| `sensor.<licence>_address` | sensor | Current address or alias |
| `sensor.<licence>_battery_voltage` | sensor | Vehicle battery voltage |
| `sensor.<licence>_last_journey_distance` | sensor | Distance of last journey (km) |
| `sensor.<licence>_last_journey_duration` | sensor | Duration of last journey (min) |
| `sensor.<licence>_last_journey_max_speed` | sensor | Maximum speed during last journey (km/h) |
| `sensor.<licence>_last_journey_avg_speed` | sensor | Average moving speed during last journey (km/h) |
| `sensor.<licence>_alarm_count` | sensor | Number of unread alarms |
| `binary_sensor.<licence>_engine` | binary_sensor | Engine running |
| `binary_sensor.<licence>_jammed` | binary_sensor | GPS/GSM signal jammed |
| `switch.<licence>_immobilizer` | switch | Block/unblock the engine |
| `calendar.<licence>_journeys` | calendar | One event per recorded journey, browseable by date |

The `last_journey_distance` sensor exposes a `geojson` attribute containing
the driven route as a GeoJSON `LineString`. This can be rendered on a
map by [ha-map-card](https://github.com/nathan-gs/ha-map-card) — see
[Dashboard examples](#dashboard-examples).

## Events

### `mi_home_journey_completed`

Fired whenever a journey is recorded (engine off or new journey detected).

Data:
- `entity_id` — MI vehicle ID
- `distance_km` — journey distance
- `max_speed` — maximum speed during journey
- `avg_speed` — average speed (excluding stops)
- `duration_min` — duration in minutes
- `waypoint_count` — number of GPS waypoints recorded

## Dashboard examples

The integration provides three building blocks for visualizing journeys, all
working together with [ha-map-card](https://github.com/nathan-gs/ha-map-card)
(HACS frontend plugin):

| Building block | What it gives you |
|---|---|
| `sensor.<licence>_last_journey_distance` (attr: `geojson`) | Always shows the full route of the most recent journey |
| `date.<licence>_journey_date` + `sensor.<licence>_journeys_for_date` (attr: `geojson`) | Pick any date, see all journeys driven that day |
| `calendar.<licence>_journeys` | Browse all stored journeys with start/end times, distance, max/avg speed |

### Recipe — full journey browser dashboard

```yaml
type: vertical-stack
cards:
  # Top: date picker
  - type: entities
    title: Journey browser
    entities:
      - entity: date.h461hn_journey_date

  # Middle: map showing routes for the picked date
  - type: custom:map-card
    entities:
      - entity: device_tracker.h461hn_location
    geojson:
      - entity: sensor.h461hn_journeys_for_date
        attribute: geojson
        color: "#df002b"
    zoom: 12

  # Bottom: calendar with the trip list
  - type: calendar
    entities:
      - calendar.h461hn_journeys
```

Pick a date in the date entity at the top → the map shows all routes from
that day → the calendar below gives you the full month's trip list with
distance, duration, max/avg speed for each.

> **Note**: HA's calendar view doesn't fire any event when you click an
> entry, so we can't auto-update the date picker on calendar click. The
> intended flow is: glance at the calendar to find the trip you want, set
> the date picker to that day. A future custom Lovelace card may add the
> click-to-jump shortcut.

### Recipe — just the latest journey

If you only want to see the most recent route without any filtering:

```yaml
type: custom:map-card
entities:
  - entity: device_tracker.h461hn_location
geojson:
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson
    color: "#df002b"
zoom: 12
```

Both `geojson` attributes are `FeatureCollection`s (the latest-journey one is
a single `Feature`) containing the route as a `LineString`, plus a `Point` at
the start and end of each journey. ha-map-card draws those points as circle
markers in the same colour as the line, so every trip gets visible endpoints.

### Recipe — route coloured by speed

The journey sensors also expose the route split into speed bands, one attribute
per band, plus a set of tappable speed labels. ha-map-card colours a whole layer
at once, so each band needs its own `geojson` source:

```yaml
type: custom:map-card
entities:
  - entity: device_tracker.h461hn_location
geojson:
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson_speed_0_30
    color: "#2e7d32"
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson_speed_30_50
    color: "#9e9d24"
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson_speed_50_80
    color: "#ef6c00"
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson_speed_80_120
    color: "#d84315"
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson_speed_120_plus
    color: "#b71c1c"
  - entity: sensor.h461hn_last_journey_distance
    attribute: geojson_speed_points
    color: "#1565c0"
```

The same attributes exist on `sensor.<licence>_journeys_for_date`, so the day
view can be colour-coded too — swap the entity in every source.

| Attribute | Contents |
|---|---|
| `geojson_speed_0_30` … `geojson_speed_120_plus` | `MultiLineString` of the stretches driven in that band |
| `geojson_speed_points` | `Point` per stretch, at its midpoint, tooltip showing that stretch's mean speed |

Notes:

- **List the points layer last**, so the markers draw above the lines and stay
  tappable.
- The points layer is styled with one colour like any other layer, so the dots
  are *labels*, not a second colour encoding.
- Reference **either** `geojson` **or** the speed bands, not both — otherwise the
  same route is shipped to the frontend twice.
- Bands that the trip never entered are still present, just empty, so a fixed
  card config keeps working from one journey to the next.

### How journeys are stored and rendered

Storage and rendering are deliberately decoupled:

- **Recording**: the MI live endpoint returns a decimated summary track —
  roughly one point per 100 m, which on a map cuts every corner. The
  integration therefore also buffers the individual positions it receives
  over the STOMP push connection and merges them into the journey when it is
  recorded, so the stored route follows the road rather than jumping between
  distant pings. The server's own points are always kept, so a vehicle whose
  push connection is down is never worse off than before — just less detailed.
- **Storage**: every completed journey is kept at full resolution in HA's
  Store. A densified journey is bigger than the ~5 KB it used to be; up to
  `max_journeys` (default 100, configurable to 1000) are kept, oldest evicted
  FIFO, so lower that option if the store gets too large for your taste.
- **Rendering**: the `geojson` attributes only ever contain *one selected
  set* of journeys at a time, sized to keep the payload sent to the frontend
  small. Routes are simplified with Douglas-Peucker — which keeps corners and
  drops straight-line filler — and then hard-capped at 500 points per line.
- **Speed bands**: the band attributes are built from the *raw* fixes before
  any simplification, because Douglas-Peucker is speed-blind and would happily
  merge a motorway stretch and the braking after it into one segment. Adjacent
  bands share the fix where the speed crossed the threshold, so the coloured
  lines touch instead of leaving a gap at every transition.
- **Recorder**: the `geojson` attribute is excluded from HA's recorder
  database. It would add kilobytes per state change and nothing can graph a
  geometry.

The full waypoints stay in storage — they're only simplified when rendered
to a sensor attribute, never thrown away.

## Example Automations

### Notify when a journey completes

```yaml
automation:
  - alias: "MI: Journey completed"
    trigger:
      - platform: event
        event_type: mi_home_journey_completed
    action:
      - service: notify.mobile_app_yourphone
        data:
          title: "Journey completed"
          message: >
            {{ trigger.event.data.distance_km }} km in
            {{ trigger.event.data.duration_min }} min
            (max {{ trigger.event.data.max_speed }} km/h)
```

### Alert when engine starts at night

```yaml
automation:
  - alias: "MI: Night engine start alert"
    trigger:
      - platform: state
        entity_id: binary_sensor.xx123xx_engine
        to: "on"
    condition:
      - condition: time
        after: "23:00:00"
        before: "06:00:00"
    action:
      - service: notify.mobile_app_yourphone
        data:
          title: "⚠️ Vehicle engine started"
          message: "At {{ now().strftime('%H:%M') }}"
```

## Roadmap

- [x] Immobilizer switch (block/unblock engine)
- [x] STOMP push for real-time position updates
- [ ] Custom Lovelace card for journey map visualization
- [ ] Calendar entity for journey history
- [ ] Alarm message details sensor

## How it works

This integration uses the same internal API that the official Moving Intelligence mobile app uses (`app.movingintelligence.com`), authenticating with your account credentials and maintaining a session cookie. Live position updates arrive in real time over a STOMP-over-SockJS connection (the same channel the mobile app uses — SockJS wraps the WebSocket, so the client connects to `/app/{server_id}/{session_id}/websocket` and exchanges enveloped frames rather than raw STOMP); slower-changing data like battery voltage, immobilizer status, and alarm messages are refreshed every few minutes. Journey boundaries are detected from the live stream and recorded with all GPS waypoints and per-point speed.

The official REST API (`api-app.movingintelligence.com`) is also supported as an optional supplementary data source if you provide an API key — but the integration is fully functional without it.

## Privacy & Security

- Credentials are stored encrypted in Home Assistant's `config_entries` database
- Session cookies are stored in HA's `.storage/` directory (encrypted at rest)
- No telemetry, no third-party connections
- All API calls go directly to Moving Intelligence servers

## Disclaimer

This is an unofficial integration. It is not affiliated with, endorsed by, or supported by Moving Intelligence B.V.

## License

MIT
