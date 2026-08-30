# Changelog

## 0.2.0

### Added

- **Speed-coloured routes.** Both journey sensors now expose the driven route
  split into speed bands — `geojson_speed_0_30`, `geojson_speed_30_50`,
  `geojson_speed_50_80`, `geojson_speed_80_120`, `geojson_speed_120_plus` — each
  a `MultiLineString` holding only the stretches driven in that band. ha-map-card
  styles a whole layer with one colour and ignores per-feature colours, so a
  colour-coded route needs one attribute (and one card source) per band. See the
  README for a ready-made card config.
- **Tappable speed labels** in `geojson_speed_points`: one `Point` per stretch,
  at its midpoint, whose tooltip shows that stretch's mean speed.
- The existing `geojson` attribute is unchanged, and remains the right choice
  for a single plain route line.

Bands are assigned per raw fix *before* simplification: Douglas-Peucker is
speed-blind and would merge a motorway stretch and the braking after it into one
segment, after which no colour rule can recover the difference. Adjacent bands
share the fix at which the speed crossed the threshold, so the lines touch
rather than leaving a gap at every transition.

All six new attributes are excluded from the recorder database, and the
exclusion list is derived from the band definitions so a band added later cannot
silently start writing geometry to disk. A realistic 25 km commute renders to
about 4 KB across all six.

### Fixed

- Simplification raised `TypeError` on a waypoint with a null latitude or
  longitude instead of skipping it. Stored journeys do not currently contain
  such waypoints, so this was latent rather than user-visible.

## 0.1.1

### Fixed

- **The live push connection still never established.** With the v0.0.9 cookie
  fix in place the server authenticates the session, but the transport was
  wrong, so every reconnect attempt (~5s) logged:

  ```
  WARNING [custom_components.mi_home.stomp] STOMP connection failed: 400, message='Invalid response status', url='wss://app.movingintelligence.com/app/websocket?token=...'
  ```

  The endpoint is SockJS, not a raw WebSocket — `GET /app/info` answers
  `{"websocket":true,"cookie_needed":true}`. SockJS requires a per-connection
  path, `/app/{server_id}/{session_id}/websocket`; the bare `/app/websocket` is
  refused with HTTP 400. The client now generates fresh ids per attempt, waits
  for the SockJS `o` (open) frame before sending CONNECT, wraps outgoing frames
  as `["FRAME"]`, and unwraps incoming `o` / `h` / `a[...]` / `c[...]`
  envelopes. The `?token=` parameter is gone: the JSESSIONID cookie is what
  authenticates the session.
- STOMP frames with an empty body could not be parsed, because the blank line
  separating headers from body was stripped along with the trailing newline.
  `CONNECTED` has an empty body, so the client would never have registered as
  connected or re-subscribed even once the transport was right.

## 0.1.0

### Added

- **Journey routes now follow the road.** The MI live endpoint
  (`rest/v1/live/light/get`) returns a decimated summary track — roughly one
  point per 100 m — and the integration stored exactly those points, so a map
  drew straight lines cutting every corner. The individual positions arriving
  over the STOMP push connection are now buffered per journey and merged into
  the recorded track (server points win on a timestamp collision). Journeys are
  denser and larger; lower `max_journeys` if the store grows beyond your taste.
- Routes are simplified with Douglas-Peucker before rendering, which keeps
  corners and drops straight-line filler, and are then hard-capped at 500
  points per line.

### Fixed

- The `geojson` attribute is no longer written to the recorder database. It
  was multiple kilobytes on every state change, for a value nothing can graph.
- `last_journey_distance`'s `geojson` had no size cap at all. With denser
  tracks it would have exceeded Home Assistant's 16 KB per-attribute limit.
- The 12 KB budget for the date-filtered `geojson` charged its per-feature
  overhead once per journey, but emits three features per journey (the line
  plus a start and end marker), so the payload could overshoot.
- Journeys were bucketed by UTC date, so a trip started at 01:00 CEST was
  filed under the previous day and the date picker showed it on the wrong
  date. Bucketing now uses Home Assistant's local timezone.

## 0.0.9

### Fixed

- STOMP live push connection never established on Home Assistant 2026.8.3. Every
  reconnect attempt (~5s) logged:

  ```
  WARNING (MainThread) [custom_components.mi_home.stomp] STOMP connection failed: ClientSession.ws_connect() got an unexpected keyword argument 'cookies'
  ```

  `aiohttp.ClientSession.ws_connect()` has never accepted a `cookies` argument —
  cookies are only sent from the session's cookie jar. The `JSESSIONID` is now
  placed on the STOMP session's cookie jar before connecting (the jar is cleared
  first, so a stale session id from a previous login cannot survive a reconnect).
  Entities were still updating via REST polling; live push updates now work again.

## 0.0.8

- Ship brand icons inside the integration.

## 0.0.7

- Include start/end Points in the main geojson FeatureCollection.

## 0.0.6

- Add start/end Point GeoJSON layers for journey markers.

## 0.0.5

- Default selected date to the most recent trip date.

## 0.0.4

- Date picker + journeys-for-date sensor.
