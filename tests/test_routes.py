"""Tests for journey track densification and GeoJSON route rendering."""
from __future__ import annotations

from datetime import date, timedelta, timezone

from conftest import const, coordinator, ha_dt, sensor

# Fixed +02:00 rather than ZoneInfo("Europe/Amsterdam"): the tzdata package is
# not guaranteed to be installed on Windows, and CEST is what matters here.
CEST = timezone(timedelta(hours=2))


def _wp(lat: float, lon: float, t: int = 0, speed: int = 50) -> dict:
    return {"lat": lat, "lon": lon, "speed": speed, "dir": 0, "time": t}


# --- Douglas-Peucker simplification -----------------------------------------


def test_simplify_collapses_a_straight_line():
    line = [_wp(51.0 + i * 0.001, 5.0, t=i) for i in range(50)]
    assert len(sensor._simplify(line, const.ROUTE_SIMPLIFY_TOLERANCE_M)) == 2


def test_simplify_keeps_a_corner():
    # North for 500m, then east for 500m — the corner must survive.
    north = [_wp(51.0 + i * 0.0009, 5.0, t=i) for i in range(6)]
    corner_lat = north[-1]["lat"]
    east = [_wp(corner_lat, 5.0 + i * 0.0014, t=10 + i) for i in range(1, 6)]
    result = sensor._simplify(north + east, const.ROUTE_SIMPLIFY_TOLERANCE_M)

    assert len(result) == 3
    assert result[0] == north[0]
    assert result[1] == north[-1]  # the corner
    assert result[-1] == east[-1]


def test_simplify_always_keeps_endpoints_and_short_inputs():
    assert sensor._simplify([], 5.0) == []
    single = [_wp(51.0, 5.0)]
    assert sensor._simplify(single, 5.0) == single
    pair = [_wp(51.0, 5.0, 0), _wp(51.1, 5.1, 1)]
    assert sensor._simplify(pair, 5.0) == pair


def test_simplify_handles_a_long_track_without_recursion_error():
    # A zigzag that defeats simplification, so every point is a candidate.
    track = [
        _wp(51.0 + i * 0.0001, 5.0 + (0.0002 if i % 2 else 0.0), t=i)
        for i in range(5000)
    ]
    result = sensor._simplify(track, 1.0)
    assert len(result) > 100  # detail kept
    assert result[0] == track[0] and result[-1] == track[-1]


def test_simplify_survives_a_degenerate_segment():
    # First and last point identical: the perpendicular-distance formula
    # divides by the segment length, which is zero here.
    track = [_wp(51.0, 5.0, 0), _wp(51.01, 5.01, 1), _wp(51.0, 5.0, 2)]
    assert len(sensor._simplify(track, 5.0)) == 3


# --- GeoJSON rendering -------------------------------------------------------


def test_coordinates_are_lon_lat_in_that_order():
    coords = sensor._to_coordinates([_wp(51.5, 5.25, 0), _wp(51.6, 5.35, 1)])
    assert coords == [[5.25, 51.5], [5.35, 51.6]]


class _FakeCoordinator:
    """Just enough coordinator surface for the attribute builders."""

    def __init__(self, journeys: list[dict], selected: date | None = None) -> None:
        self._journeys = journeys
        self._selected = selected

    def get_journeys(self, _eid: int) -> list[dict]:
        return self._journeys

    def get_selected_date(self, _eid: int) -> date:
        return self._selected or date(2026, 4, 7)

    def get_journeys_on_date(self, _eid: int, target: date) -> list[dict]:
        return [j for j in self._journeys if j["_date"] == target]


def _journey(points: list[dict], on: date = date(2026, 4, 7)) -> dict:
    return {
        "start_time": points[0]["time"],
        "end_time": points[-1]["time"],
        "start_location": {"lat": points[0]["lat"], "lon": points[0]["lon"]},
        "end_location": {"lat": points[-1]["lat"], "lon": points[-1]["lon"]},
        "distance_km": 2.8,
        "max_speed": 80,
        "avg_speed": 45,
        "waypoint_count": len(points),
        "waypoints": points,
        "_date": on,
    }


def test_last_journey_geojson_is_a_linestring_in_lon_lat():
    points = [_wp(51.0 + i * 0.001, 5.0 + i * 0.002, t=i) for i in range(30)]
    attrs = sensor._journey_attrs(_FakeCoordinator([_journey(points)]), 1)

    geo = attrs["geojson"]
    assert geo["type"] == "Feature"
    assert geo["geometry"]["type"] == "LineString"
    lon, lat = geo["geometry"]["coordinates"][0]
    assert (lat, lon) == (51.0, 5.0)


def test_last_journey_geojson_is_capped():
    # A dense zigzag: simplification cannot thin it, so the hard cap must.
    points = [
        _wp(51.0 + i * 0.0002, 5.0 + (0.0004 if i % 2 else 0.0), t=i)
        for i in range(4000)
    ]
    attrs = sensor._journey_attrs(_FakeCoordinator([_journey(points)]), 1)
    assert len(attrs["geojson"]["geometry"]["coordinates"]) <= const.MAX_ROUTE_POINTS


def test_no_geojson_without_a_usable_journey():
    assert sensor._journey_attrs(_FakeCoordinator([]), 1) == {}

    one_point = _journey([_wp(51.0, 5.0, 0)])
    assert "geojson" not in sensor._journey_attrs(_FakeCoordinator([one_point]), 1)


def test_date_feature_collection_skips_short_journeys():
    good = _journey([_wp(51.0, 5.0, 0), _wp(51.01, 5.01, 1)])
    short = _journey([_wp(52.0, 6.0, 2)])
    attrs = sensor._journeys_for_date_attrs(_FakeCoordinator([good, short]), 1)

    geo = attrs["geojson"]
    assert geo["type"] == "FeatureCollection"
    # One LineString plus its start and end Point — nothing from the short one.
    kinds = [f["geometry"]["type"] for f in geo["features"]]
    assert kinds == ["LineString", "Point", "Point"]


def test_date_budget_accounts_for_the_point_features():
    # Enough journeys that the Point overhead alone would blow the old budget.
    journeys = [
        _journey([_wp(51.0 + i, 5.0, t=i * 10), _wp(51.1 + i, 5.1, t=i * 10 + 5)])
        for i in range(15)
    ]
    attrs = sensor._journeys_for_date_attrs(_FakeCoordinator(journeys), 1)
    import json

    assert len(json.dumps(attrs["geojson"])) < 16_000


def test_geometry_is_kept_out_of_the_recorder():
    assert "geojson" in sensor.MiSensor._unrecorded_attributes


# --- Live-position track buffer ----------------------------------------------


def _coord() -> "coordinator.MiHomeCoordinator":
    c = coordinator.MiHomeCoordinator.__new__(coordinator.MiHomeCoordinator)
    c._live_track = {}
    c._last_route_start = {}
    c._last_engine_on = {}
    c._last_route_points = {}
    c._journeys = {}
    return c


def test_track_buffer_appends_moving_positions():
    c = _coord()
    c._append_track_point(1, {"latitude": 51.0, "longitude": 5.0, "date": 10}, True, True)
    c._append_track_point(1, {"latitude": 51.1, "longitude": 5.1, "date": 20}, True, True)
    assert [p["time"] for p in c._live_track[1]] == [10, 20]


def test_track_buffer_skips_duplicates_and_parked_positions():
    c = _coord()
    base = {"latitude": 51.0, "longitude": 5.0, "date": 10}
    c._append_track_point(1, base, True, True)
    c._append_track_point(1, dict(base), True, True)  # same fix again
    c._append_track_point(1, {**base, "date": 11}, True, True)  # not moving
    assert len(c._live_track[1]) == 1

    c._append_track_point(2, {"latitude": 52.0, "longitude": 6.0, "date": 5}, False, False)
    assert 2 not in c._live_track


def test_track_buffer_keeps_the_final_fix_of_a_trip():
    # engineOn just went False: that position still belongs to this journey.
    c = _coord()
    c._append_track_point(1, {"latitude": 51.0, "longitude": 5.0, "date": 10}, False, True)
    assert len(c._live_track[1]) == 1


def test_track_buffer_is_capped():
    c = _coord()
    for i in range(const.MAX_TRACK_POINTS + 50):
        c._append_track_point(
            1, {"latitude": 51.0 + i * 0.0001, "longitude": 5.0, "date": i}, True, True
        )
    track = c._live_track[1]
    assert len(track) == const.MAX_TRACK_POINTS
    assert track[-1]["time"] == const.MAX_TRACK_POINTS + 49  # newest kept


def test_merge_prefers_the_server_point_and_sorts_by_time():
    c = _coord()
    c._live_track[1] = [_wp(51.5, 5.5, t=15), _wp(51.9, 5.9, t=25, speed=99)]
    server = [_wp(51.0, 5.0, t=10), _wp(51.9, 5.0, t=25), _wp(52.0, 6.0, t=30)]

    merged = c._merge_track(1, server)

    assert [p["time"] for p in merged] == [10, 15, 25, 30]
    assert merged[2]["lon"] == 5.0  # server wins the t=25 collision


def test_merge_without_a_buffer_returns_the_server_points():
    c = _coord()
    server = [_wp(51.0, 5.0, t=10), _wp(52.0, 6.0, t=30)]
    assert c._merge_track(1, server) is server


# --- Journey recording end to end -------------------------------------------


class _FakeHass:
    def async_create_background_task(self, coro, name=None):
        coro.close()

    class bus:
        @staticmethod
        def async_fire(*_args, **_kwargs):
            return None


class _FakeEntry:
    options: dict = {}


def _recording_coord() -> "coordinator.MiHomeCoordinator":
    c = _coord()
    c.hass = _FakeHass()
    c.config_entry = _FakeEntry()
    return c


def _server_point(lat: float, lon: float, t: int) -> dict:
    return {"latitude": lat, "longitude": lon, "speed": 50, "direction": 0, "date": t}


def test_recorded_journey_merges_the_buffered_positions():
    c = _recording_coord()
    c._live_track[1] = [_wp(51.05, 5.05, t=15), _wp(51.15, 5.15, t=25)]
    c._record_journey(1, [_server_point(51.0, 5.0, 10), _server_point(51.2, 5.2, 30)])

    journey = c._journeys["1"][0]
    assert journey["waypoint_count"] == 4
    assert [w["time"] for w in journey["waypoints"]] == [10, 15, 25, 30]
    assert journey["start_time"] == 10 and journey["end_time"] == 30


def test_journey_boundary_resets_the_buffer():
    c = _recording_coord()
    # First observation of an in-progress trip.
    c._detect_journey(1, {"routeStartDate": 100, "engineOn": True, "routePoints": []})
    for t in (110, 120):
        c._detect_journey(
            1,
            {
                "routeStartDate": 100,
                "engineOn": True,
                "routePoints": [_server_point(51.0, 5.0, 100)],
                "latitude": 51.0 + t * 0.0001,
                "longitude": 5.0,
                "date": t,
            },
        )
    assert len(c._live_track[1]) == 2

    # Engine off ends the journey.
    c._detect_journey(
        1,
        {
            "routeStartDate": 100,
            "engineOn": False,
            "routePoints": [_server_point(51.0, 5.0, 100), _server_point(51.3, 5.0, 130)],
        },
    )
    assert 1 not in c._live_track
    recorded = c._journeys["1"][0]
    # Both server points plus the two buffered fixes.
    assert recorded["waypoint_count"] == 4

    # A new trip must not inherit the previous one's points. The update that
    # carries the new routeStartDate is a boundary update, so its position is
    # deliberately not buffered; the one after it is.
    c._detect_journey(
        1,
        {
            "routeStartDate": 200,
            "engineOn": True,
            "routePoints": [_server_point(52.0, 6.0, 200)],
            "latitude": 52.0,
            "longitude": 6.0,
            "date": 205,
        },
    )
    assert c._live_track.get(1, []) == []
    assert len(c._journeys["1"]) == 1  # the old journey was not recorded twice

    c._detect_journey(
        1,
        {
            "routeStartDate": 200,
            "engineOn": True,
            "routePoints": [_server_point(52.0, 6.0, 200)],
            "latitude": 52.01,
            "longitude": 6.0,
            "date": 210,
        },
    )
    assert [p["time"] for p in c._live_track[1]] == [210]


# --- Local-date bucketing ----------------------------------------------------


def test_journeys_bucket_by_local_date_not_utc():
    ha_dt.DEFAULT_TIME_ZONE = CEST
    try:
        # 2026-04-07 23:30 UTC == 2026-04-08 01:30 in Amsterdam (CEST).
        assert coordinator._local_date(1_775_604_600) == date(2026, 4, 8)
    finally:
        ha_dt.DEFAULT_TIME_ZONE = None
