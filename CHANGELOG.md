# Changelog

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
