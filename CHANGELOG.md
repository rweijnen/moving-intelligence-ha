# Changelog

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
