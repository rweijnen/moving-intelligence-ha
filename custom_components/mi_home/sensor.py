"""Sensor platform for Moving Intelligence."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from math import cos, radians
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfElectricPotential, UnitOfSpeed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN,
    GEOJSON_BUDGET_BYTES,
    GEOJSON_BYTES_PER_COORD,
    GEOJSON_BYTES_PER_FEATURE,
    GEOJSON_BYTES_PER_LINE,
    GEOJSON_BYTES_PER_POINT,
    GEOJSON_BYTES_PER_SPEED_LAYER,
    GEOJSON_SPEED_LINES_BUDGET_BYTES,
    GEOJSON_SPEED_POINTS_BUDGET_BYTES,
    MAX_ROUTE_POINTS,
    MAX_SPEED_RUNS,
    MIN_RUN_SEGMENTS,
    ROUTE_SIMPLIFY_ESCALATION_M,
    ROUTE_SIMPLIFY_TOLERANCE_M,
    SPEED_BUCKETS,
    SPEED_POINTS_ATTRIBUTE,
    SPEED_POINTS_MAX,
)
from .coordinator import MiHomeCoordinator
from .device_tracker import build_device_info


@dataclass(frozen=True, kw_only=True)
class MiSensorDescription(SensorEntityDescription):
    """Description for an MI sensor."""

    value_fn: Callable[[MiHomeCoordinator, int], Any]
    attrs_fn: Callable[[MiHomeCoordinator, int], dict[str, Any]] | None = None


def _live(coord: MiHomeCoordinator, eid: int) -> dict:
    return (coord.data or {}).get("live", {}).get(eid, {}) or {}


def _location(coord: MiHomeCoordinator, eid: int) -> dict:
    return _live(coord, eid).get("location", {}) or {}


def _format_address(coord: MiHomeCoordinator, eid: int) -> str | None:
    loc = _location(coord, eid)
    if not loc:
        return None
    if loc.get("alias"):
        return loc["alias"][:255]
    parts: list[str] = []
    if loc.get("road"):
        road = loc["road"]
        if loc.get("houseNumber"):
            road = f"{road} {loc['houseNumber']}"
        parts.append(road)
    if loc.get("city"):
        parts.append(loc["city"])
    return (", ".join(parts) or None) and ", ".join(parts)[:255]


def _address_attrs(coord: MiHomeCoordinator, eid: int) -> dict[str, Any]:
    loc = _location(coord, eid)
    return {
        k: loc[k]
        for k in ("road", "houseNumber", "postalCode", "city", "country", "alias")
        if loc.get(k)
    }


def _last_journey(coord: MiHomeCoordinator, eid: int) -> dict | None:
    journeys = coord.get_journeys(eid)
    return journeys[-1] if journeys else None


def _journey_distance(coord: MiHomeCoordinator, eid: int) -> float | None:
    j = _last_journey(coord, eid)
    return j.get("distance_km") if j else None


def _journey_duration(coord: MiHomeCoordinator, eid: int) -> int | None:
    j = _last_journey(coord, eid)
    if not j:
        return None
    start = j.get("start_time", 0)
    end = j.get("end_time", 0)
    return round((end - start) / 60) if start and end else None


def _journey_max_speed(coord: MiHomeCoordinator, eid: int) -> int | None:
    j = _last_journey(coord, eid)
    return j.get("max_speed") if j else None


def _journey_avg_speed(coord: MiHomeCoordinator, eid: int) -> int | None:
    j = _last_journey(coord, eid)
    return j.get("avg_speed") if j else None


# --- Date-filtered journey rendering ---

_EARTH_RADIUS_M = 6_371_000


def _simplify(waypoints: list[dict], tolerance_m: float) -> list[dict]:
    """Douglas-Peucker simplification of a waypoint list."""
    return [waypoints[i] for i in _simplify_indices(waypoints, tolerance_m)]


def _simplify_indices(waypoints: list[dict], tolerance_m: float) -> list[int]:
    """Indices of the waypoints Douglas-Peucker keeps.

    Keeps the corners that make a route recognisable as following the road and
    drops the straight-line filler in between — unlike uniform sampling, which
    is just as likely to throw a corner away as a redundant point.

    Distances use an equirectangular projection around the track's mean
    latitude: at journey scale the error is far below the tolerance, and it
    avoids a geodesy dependency. Iterative rather than recursive so a long
    track cannot hit the recursion limit.
    """
    n = len(waypoints)
    if n < 3:
        return list(range(n))

    lat0 = radians(sum(w["lat"] for w in waypoints) / n)
    scale = _EARTH_RADIUS_M * radians(1.0)
    xs = [w["lon"] * scale * cos(lat0) for w in waypoints]
    ys = [w["lat"] * scale for w in waypoints]

    keep = [False] * n
    keep[0] = keep[n - 1] = True
    stack = [(0, n - 1)]
    while stack:
        first, last = stack.pop()
        if last <= first + 1:
            continue
        x1, y1, x2, y2 = xs[first], ys[first], xs[last], ys[last]
        dx, dy = x2 - x1, y2 - y1
        seg_len = (dx * dx + dy * dy) ** 0.5
        max_dist = -1.0
        index = first
        for i in range(first + 1, last):
            if seg_len == 0:
                # Degenerate segment (start == end): fall back to the distance
                # from the shared endpoint.
                dist = ((xs[i] - x1) ** 2 + (ys[i] - y1) ** 2) ** 0.5
            else:
                dist = abs(dy * xs[i] - dx * ys[i] + x2 * y1 - y2 * x1) / seg_len
            if dist > max_dist:
                max_dist = dist
                index = i
        if max_dist > tolerance_m:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))
    return [i for i, k in enumerate(keep) if k]


def _usable(waypoints: list[dict]) -> list[dict]:
    """Drop waypoints without a usable position.

    The geometry helpers average coordinates, so a None would raise rather than
    simply be skipped the way _to_coordinates skips it.
    """
    return [
        w
        for w in waypoints
        if isinstance(w.get("lat"), (int, float))
        and isinstance(w.get("lon"), (int, float))
    ]


def _render_points(waypoints: list[dict], max_points: int) -> list[dict]:
    """Reduce a waypoint list for rendering: simplify, then hard-cap."""
    simplified = _simplify(_usable(waypoints), ROUTE_SIMPLIFY_TOLERANCE_M)
    return _downsample(simplified, max_points)


def _to_coordinates(waypoints: list[dict]) -> list[list[float]]:
    """Convert waypoints to GeoJSON coordinate pairs — [lon, lat], per RFC 7946."""
    return [
        [round(w["lon"], 6), round(w["lat"], 6)]
        for w in waypoints
        if w.get("lat") is not None and w.get("lon") is not None
    ]


def _downsample(waypoints: list[dict], target: int) -> list[dict]:
    """Reduce a waypoint list to roughly target points by uniform sampling."""
    n = len(waypoints)
    if n <= target or target < 2:
        return waypoints
    step = (n - 1) / (target - 1)
    return [waypoints[round(i * step)] for i in range(target)]


# --- Speed-coloured route layers ---
#
# ha-map-card styles a whole layer with a single colour, so the only way to show
# speed as colour is one attribute per speed band, each referenced by its own
# geojson source in the card config.
#
# Bucketing happens on the RAW fixes, before any simplification. Douglas-Peucker
# is speed-blind: on a straight motorway approach to a red light it collapses
# kilometres from 120 km/h down to 0 into a single segment, and no bucket rule
# can recover the colours afterwards. So: buckets first, then simplify each run
# on its own, where a run can never span a colour change.


def _speed_bucket(speed: Any) -> int | None:
    """Index into SPEED_BUCKETS for a speed, or None if it is unusable.

    Bands are half-open [lo, hi); the last one is unbounded, and a reading below
    the first band (a negative) is clamped into it.
    """
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        return None
    if speed != speed:  # NaN
        return None
    value = max(speed, SPEED_BUCKETS[0][0])
    for index, (_lo, hi, _attr, _label) in enumerate(SPEED_BUCKETS):
        if hi is None or value < hi:
            return index
    return len(SPEED_BUCKETS) - 1


def _bucket_indices(waypoints: list[dict]) -> list[int]:
    """Per-fix band index, unusable speeds carried forward, spikes smoothed.

    A median-of-3 pass removes single-fix excursions; without it a vehicle
    hovering at 49/51 km/h starts a new coloured run every other fix.
    """
    raw = [_speed_bucket(w.get("speed")) for w in waypoints]
    first_known = next((b for b in raw if b is not None), 0)
    filled: list[int] = []
    previous = first_known
    for bucket in raw:
        previous = previous if bucket is None else bucket
        filled.append(previous)
    if len(filled) < 3:
        return filled
    smoothed = list(filled)
    for i in range(1, len(filled) - 1):
        smoothed[i] = sorted(filled[i - 1 : i + 2])[1]
    return smoothed


def _run_spans(labels: list[int]) -> list[tuple[int, int]]:
    """Inclusive index spans of equal consecutive labels."""
    if not labels:
        return []
    spans = []
    start = 0
    for i in range(1, len(labels)):
        if labels[i] != labels[start]:
            spans.append((start, i - 1))
            start = i
    spans.append((start, len(labels) - 1))
    return spans


def _merge_short_runs(labels: list[int], min_segments: int) -> list[int]:
    """Relabel runs shorter than min_segments into their larger neighbour.

    Works on the label array and re-derives the runs each pass rather than
    splicing run tuples, which gets the shared-boundary bookkeeping wrong.
    """
    merged = list(labels)
    while True:
        spans = _run_spans(merged)
        if len(spans) < 2:
            return merged
        for i, (start, end) in enumerate(spans):
            if end - start >= min_segments:
                continue
            before = spans[i - 1][1] - spans[i - 1][0] if i > 0 else -1
            after = spans[i + 1][1] - spans[i + 1][0] if i + 1 < len(spans) else -1
            neighbour = spans[i - 1] if before >= after else spans[i + 1]
            label = merged[neighbour[0]]
            for k in range(start, end + 1):
                merged[k] = label
            break
        else:
            return merged


def _speed_runs(
    waypoints: list[dict], min_segments: int
) -> list[tuple[int, int, int, int]]:
    """(band, start, end, own_start) runs; consecutive runs share their boundary fix.

    Sharing the boundary is what makes the coloured lines touch: the previous
    run's last coordinate is the next run's first. Grouping fixes by band without
    it leaves a visible gap at every transition. The shared fix belongs to the
    band of the later fix, so a colour changes at most half a segment late.

    own_start is the run's first fix excluding that shared one, so a speed label
    describes only the stretch actually driven in this band.
    """
    labels = _merge_short_runs(_bucket_indices(waypoints), min_segments)
    spans = _run_spans(labels)
    runs = []
    for i, (start, end) in enumerate(spans):
        first = spans[i - 1][1] if i > 0 else start
        if end > first:
            runs.append((labels[start], first, end, start))
    return runs


def _fit_runs(waypoints: list[dict], max_runs: int) -> list[tuple[int, int, int, int]]:
    """Runs for one journey, merging harder until there are at most max_runs."""
    min_segments = MIN_RUN_SEGMENTS
    runs = _speed_runs(waypoints, min_segments)
    while len(runs) > max_runs and min_segments < len(waypoints):
        min_segments *= 2
        runs = _speed_runs(waypoints, min_segments)
    return runs


def _allocate(needs: list[int], budget: int) -> list[int]:
    """Split a coordinate budget over runs: exact need if it fits, else prorated."""
    total = sum(needs)
    if total <= budget or total == 0:
        return list(needs)
    quotas = [max(2, budget * need // total) for need in needs]
    while sum(quotas) > budget:
        largest = max(range(len(quotas)), key=lambda k: quotas[k])
        if quotas[largest] <= 2:
            break
        quotas[largest] -= 1
    return quotas


def _dedupe(coordinates: list[list[float]]) -> list[list[float]]:
    """Drop consecutive identical positions left behind by rounding to 6 decimals."""
    out: list[list[float]] = []
    for coord in coordinates:
        if not out or coord != out[-1]:
            out.append(coord)
    return out


def _render_run(
    waypoints: list[dict], start: int, end: int, quota: int
) -> list[list[float]]:
    """Reduce one run to at most quota coordinates.

    Raising the simplification tolerance is tried first because it keeps corners;
    uniform downsampling is the last resort. Returns [] for anything that cannot
    make a valid two-position line.
    """
    run = waypoints[start : end + 1]
    # _downsample hands back its whole input when the target is below 2, which
    # would blow the budget in exactly the case being economised.
    target = max(2, quota)
    reduced = run
    for tolerance in ROUTE_SIMPLIFY_ESCALATION_M:
        reduced = _simplify(run, tolerance)
        if len(reduced) <= target:
            break
    if len(reduced) > target:
        reduced = _downsample(reduced, target)
    coordinates = _dedupe(_to_coordinates(reduced))
    return coordinates if len(coordinates) >= 2 else []


def _run_mean_speed(waypoints: list[dict], start: int, end: int) -> int:
    """Mean speed over a run, ignoring unusable readings."""
    speeds = [
        w["speed"]
        for w in waypoints[start : end + 1]
        if isinstance(w.get("speed"), (int, float)) and not isinstance(w["speed"], bool)
    ]
    return round(sum(speeds) / len(speeds)) if speeds else 0


def _speed_layers(journeys: list[dict]) -> dict[str, Any]:
    """Build every speed-band layer plus the speed-label points.

    One entry point for both sensors, so the budget logic exists once. Runs never
    span a journey boundary, so two trips in the same band stay two separate
    lines instead of one line leaping between them.
    """
    entries: list[tuple[int, list[dict], int, int, int]] = []
    for journey in journeys:
        waypoints = _usable(journey.get("waypoints") or [])
        if len(waypoints) < 2:
            continue
        for band, start, end, own in _fit_runs(waypoints, MAX_SPEED_RUNS):
            entries.append((band, waypoints, start, end, own))

    # Cap the total across journeys, keeping the longest runs: they carry the
    # most road and survive thinning best.
    if len(entries) > MAX_SPEED_RUNS:
        entries = sorted(entries, key=lambda e: e[3] - e[2], reverse=True)[
            :MAX_SPEED_RUNS
        ]

    lines: dict[int, list[list[list[float]]]] = {
        index: [] for index in range(len(SPEED_BUCKETS))
    }
    if entries:
        fixed = len(SPEED_BUCKETS) * GEOJSON_BYTES_PER_SPEED_LAYER
        available = (
            GEOJSON_SPEED_LINES_BUDGET_BYTES
            - fixed
            - len(entries) * GEOJSON_BYTES_PER_LINE
        )
        budget = max(2 * len(entries), available // GEOJSON_BYTES_PER_COORD)
        needs = [
            len(_simplify_indices(wps[start : end + 1], ROUTE_SIMPLIFY_TOLERANCE_M))
            for _band, wps, start, end, _own in entries
        ]
        for (band, wps, start, end, _own), quota in zip(
            entries, _allocate(needs, budget)
        ):
            coordinates = _render_run(wps, start, end, quota)
            if coordinates:
                lines[band].append(coordinates)

    attrs: dict[str, Any] = {}
    for index, (_lo, _hi, attribute, label) in enumerate(SPEED_BUCKETS):
        # Empty bands are still emitted, so a card config naming all five layers
        # keeps working on a journey that never entered one of them.
        attrs[attribute] = {
            "type": "Feature",
            "geometry": {"type": "MultiLineString", "coordinates": lines[index]},
            "properties": {"speed_range": label},
        }

    # One tappable label per run, at its midpoint, carrying the run's mean speed.
    # Uniform sampling costs the same bytes for arbitrary numbers; a run midpoint
    # answers the question someone taps to ask: how fast was this stretch?
    max_points = min(
        SPEED_POINTS_MAX,
        max(0, (GEOJSON_SPEED_POINTS_BUDGET_BYTES - 40) // GEOJSON_BYTES_PER_POINT),
    )
    labelled = entries
    if len(labelled) > max_points:
        labelled = sorted(labelled, key=lambda e: e[3] - e[2], reverse=True)[:max_points]
    features = []
    for _band, wps, _start, end, own in labelled:
        middle = wps[(own + end) // 2]
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(middle["lon"], 6), round(middle["lat"], 6)],
                },
                # Pre-formatted: the card dumps properties straight into the tooltip.
                "properties": {"speed": f"{_run_mean_speed(wps, own, end)} km/h"},
            }
        )
    attrs[SPEED_POINTS_ATTRIBUTE] = {"type": "FeatureCollection", "features": features}
    return attrs


# Single-entry cache per (coordinator, entity, sensor). extra_state_attributes is
# a property recomputed on every state write, and STOMP pushes fire every few
# seconds; without this, six layers are rebuilt from thousands of waypoints each
# time, inside the event loop.
_SPEED_LAYER_CACHE: dict[tuple, tuple] = {}


def _speed_layers_cached(slot: tuple, key: Any, journeys: list[dict]) -> dict[str, Any]:
    """_speed_layers, recomputed only when key changes."""
    cached = _SPEED_LAYER_CACHE.get(slot)
    if cached is not None and cached[0] == key:
        return cached[1]
    layers = _speed_layers(journeys)
    _SPEED_LAYER_CACHE[slot] = (key, layers)
    return layers


def _journeys_for_date(coord: MiHomeCoordinator, eid: int) -> list[dict]:
    target = coord.get_selected_date(eid)
    return coord.get_journeys_on_date(eid, target)


def _journeys_for_date_count(coord: MiHomeCoordinator, eid: int) -> int:
    return len(_journeys_for_date(coord, eid))


def _journeys_for_date_attrs(
    coord: MiHomeCoordinator, eid: int
) -> dict[str, Any]:
    target = coord.get_selected_date(eid)
    journeys = _journeys_for_date(coord, eid)
    attrs: dict[str, Any] = {
        "selected_date": target.isoformat(),
        "journey_count": len(journeys),
    }
    if not journeys:
        attrs["geojson"] = {"type": "FeatureCollection", "features": []}
        return attrs

    # Decide how many waypoints each feature can carry, given the budget.
    # Each journey emits three features: the LineString plus a start and an end
    # Point, so the per-feature overhead is charged 3n times, not n.
    n = len(journeys)
    available = GEOJSON_BUDGET_BYTES - 3 * n * GEOJSON_BYTES_PER_FEATURE
    if available < 100:
        # Too many journeys for the budget — degrade gracefully.
        max_points = 10
    else:
        max_points = max(
            20, min(MAX_ROUTE_POINTS, available // (n * GEOJSON_BYTES_PER_COORD))
        )

    features = []
    for j in journeys:
        wps = j.get("waypoints") or []
        if len(wps) < 2:
            continue
        coords = _to_coordinates(_render_points(wps, max_points))
        if len(coords) < 2:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {
                "start_time": (
                    datetime.fromtimestamp(j["start_time"], tz=timezone.utc).isoformat()
                    if j.get("start_time") else None
                ),
                "end_time": (
                    datetime.fromtimestamp(j["end_time"], tz=timezone.utc).isoformat()
                    if j.get("end_time") else None
                ),
                "distance_km": j.get("distance_km"),
                "max_speed": j.get("max_speed"),
                "avg_speed": j.get("avg_speed"),
                "waypoint_count": len(coords),
            },
        })

    # Add Point features for start/end of each journey to the main geojson
    # FeatureCollection. ha-map-card renders Points as L.circleMarker so they
    # show up as visible dots at the route endpoints.
    #
    # We keep these in the SAME FeatureCollection (rather than separate
    # attributes) because ha-map-card 1.14.3 has a bug where multiple geojson
    # layers from the same entity silently drop all but the last layer.
    point_features: list[dict] = []
    for j in journeys:
        wps = j.get("waypoints") or []
        if len(wps) < 2:
            continue
        first = wps[0]
        last = wps[-1]
        point_features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(first["lon"], 6), round(first["lat"], 6)],
            },
            "properties": {"kind": "start"},
        })
        point_features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(last["lon"], 6), round(last["lat"], 6)],
            },
            "properties": {"kind": "end"},
        })

    attrs["geojson"] = {
        "type": "FeatureCollection",
        "features": features + point_features,
    }
    attrs.update(
        _speed_layers_cached(
            (id(coord), eid, "journeys_for_date"),
            (
                target,
                tuple(j.get("start_time") for j in journeys),
                sum(len(j.get("waypoints") or []) for j in journeys),
            ),
            journeys,
        )
    )
    return attrs


def _journey_attrs(coord: MiHomeCoordinator, eid: int) -> dict[str, Any]:
    journeys = coord.get_journeys(eid)
    if not journeys:
        return {}
    j = journeys[-1]
    attrs: dict[str, Any] = {
        "waypoint_count": j.get("waypoint_count"),
        "total_journeys_stored": len(journeys),
    }
    if j.get("start_time"):
        attrs["start_time"] = datetime.fromtimestamp(
            j["start_time"], tz=timezone.utc
        ).isoformat()
    if j.get("end_time"):
        attrs["end_time"] = datetime.fromtimestamp(
            j["end_time"], tz=timezone.utc
        ).isoformat()
    if j.get("start_location"):
        attrs["start_lat"] = j["start_location"].get("lat")
        attrs["start_lon"] = j["start_location"].get("lon")
    if j.get("end_location"):
        attrs["end_lat"] = j["end_location"].get("lat")
        attrs["end_lon"] = j["end_location"].get("lon")
    # GeoJSON LineString for ha-map-card and similar frontend cards.
    # Simplified and capped: stored tracks are now dense enough that a raw
    # motorway trip would blow HA's 16KB per-attribute limit.
    waypoints = j.get("waypoints") or []
    if len(waypoints) >= 2:
        coordinates = _to_coordinates(_render_points(waypoints, MAX_ROUTE_POINTS))
        if len(coordinates) >= 2:
            attrs["geojson"] = {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": coordinates,
                },
                "properties": {
                    "distance_km": j.get("distance_km"),
                    "max_speed": j.get("max_speed"),
                    "avg_speed": j.get("avg_speed"),
                },
            }
        attrs.update(
            _speed_layers_cached(
                (id(coord), eid, "last_journey"),
                (j.get("start_time"), len(waypoints)),
                [j],
            )
        )
    return attrs


def _alarm_count(coord: MiHomeCoordinator, eid: int) -> int:
    return len((coord.data or {}).get("alarms", []))


def _battery_voltage(coord: MiHomeCoordinator, eid: int) -> float | None:
    return (coord.data or {}).get("battery", {}).get(eid)


SENSOR_DESCRIPTIONS: tuple[MiSensorDescription, ...] = (
    MiSensorDescription(
        key="speed",
        translation_key="speed",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c, e: _live(c, e).get("speed"),
    ),
    MiSensorDescription(
        key="address",
        translation_key="address",
        value_fn=_format_address,
        attrs_fn=_address_attrs,
    ),
    MiSensorDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_battery_voltage,
    ),
    MiSensorDescription(
        key="last_journey_distance",
        translation_key="last_journey_distance",
        native_unit_of_measurement="km",
        value_fn=_journey_distance,
        attrs_fn=_journey_attrs,
    ),
    MiSensorDescription(
        key="last_journey_duration",
        translation_key="last_journey_duration",
        native_unit_of_measurement="min",
        value_fn=_journey_duration,
    ),
    MiSensorDescription(
        key="last_journey_max_speed",
        translation_key="last_journey_max_speed",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=_journey_max_speed,
    ),
    MiSensorDescription(
        key="last_journey_avg_speed",
        translation_key="last_journey_avg_speed",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=_journey_avg_speed,
    ),
    MiSensorDescription(
        key="journeys_for_date",
        translation_key="journeys_for_date",
        value_fn=_journeys_for_date_count,
        attrs_fn=_journeys_for_date_attrs,
    ),
    MiSensorDescription(
        key="alarm_count",
        translation_key="alarm_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_alarm_count,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MI sensor entities."""
    coordinator: MiHomeCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = []
    for eid in coordinator.entity_ids:
        info = coordinator.entities_info.get(eid, {})
        for desc in SENSOR_DESCRIPTIONS:
            entities.append(MiSensor(coordinator, entry, eid, info, desc))
    async_add_entities(entities)


class MiSensor(CoordinatorEntity[MiHomeCoordinator], SensorEntity):
    """Generic MI sensor driven by an entity description + value_fn."""

    _attr_has_entity_name = True
    # The geojson blob is multiple kilobytes and changes on every journey;
    # writing it to home-assistant_v2.db on each state change bloats the
    # recorder for no benefit — nobody graphs a geometry.
    # Derived from the constants, never hand-listed: a band added later must not
    # silently start writing kilobytes of geometry into the recorder database.
    _unrecorded_attributes = frozenset(
        {"geojson", SPEED_POINTS_ATTRIBUTE, *(b[2] for b in SPEED_BUCKETS)}
    )
    entity_description: MiSensorDescription

    def __init__(
        self,
        coordinator: MiHomeCoordinator,
        entry: ConfigEntry,
        entity_id: int,
        info: dict,
        description: MiSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._mi_entity_id = entity_id
        licence = info.get("license", "unknown").replace("-", "").lower()
        self._attr_unique_id = f"{entry.entry_id}_{licence}_{description.key}"
        self._attr_device_info = build_device_info(entity_id, info)

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator, self._mi_entity_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self.entity_description.attrs_fn is None:
            return {}
        return self.entity_description.attrs_fn(self.coordinator, self._mi_entity_id)
