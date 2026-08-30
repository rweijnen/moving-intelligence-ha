"""Tests for the speed-coloured route layers and the speed-label points."""
from __future__ import annotations

import json
from datetime import date

from conftest import const, sensor

BANDS = [b[2] for b in const.SPEED_BUCKETS]


def _wp(lat: float, lon: float, speed, t: int = 0) -> dict:
    return {"lat": lat, "lon": lon, "speed": speed, "dir": 0, "time": t}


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


def _lines(layers: dict, attribute: str) -> list[list[list[float]]]:
    return layers[attribute]["geometry"]["coordinates"]


def _all_lines(layers: dict) -> list[list[list[float]]]:
    return [line for band in BANDS for line in _lines(layers, band)]


def _track(speeds: list, lat_step: float = 0.0003) -> list[dict]:
    """A straight northbound track, one fix per speed."""
    return [
        _wp(51.0 + i * lat_step, 5.0, speed, t=i * 10) for i, speed in enumerate(speeds)
    ]


# --- Connectivity: the whole point of run seeding ----------------------------


def test_bands_touch_at_every_transition():
    # 20 km/h, then 60, then 100 — three bands, two transitions.
    track = _track([20] * 12 + [60] * 12 + [100] * 12)
    layers = sensor._speed_layers([_journey(track)])

    lines = sorted(_all_lines(layers), key=lambda line: line[0][1])
    assert len(lines) == 3, lines

    for earlier, later in zip(lines, lines[1:]):
        # The shared fix: one band's last coordinate IS the next band's first.
        assert earlier[-1] == later[0]


def test_each_band_holds_only_its_own_speeds():
    track = _track([20] * 12 + [60] * 12 + [100] * 12)
    layers = sensor._speed_layers([_journey(track)])

    assert len(_lines(layers, "geojson_speed_0_30")) == 1
    assert len(_lines(layers, "geojson_speed_50_80")) == 1
    assert len(_lines(layers, "geojson_speed_80_120")) == 1
    assert _lines(layers, "geojson_speed_30_50") == []
    assert _lines(layers, "geojson_speed_120_plus") == []


# --- The reason for bucketing before simplifying -----------------------------


def test_a_long_fast_straight_is_not_repainted_by_a_slow_tail():
    # 3 km straight at 100 km/h, then a full deceleration to a stop. Douglas-
    # Peucker collapses the straight to two points, so simplifying *before*
    # bucketing would average the whole stretch down into a middle band.
    straight = _track([100] * 60)
    decel = [
        _wp(51.018 + i * 0.00005, 5.0, max(0, 100 - i * 3.5), t=600 + i * 10)
        for i in range(30)
    ]
    layers = sensor._speed_layers([_journey(straight + decel)])

    fast = _lines(layers, "geojson_speed_80_120")
    assert fast, "the motorway stretch lost its band"
    fast_span = max(c[1] for c in fast[0]) - min(c[1] for c in fast[0])
    straight_span = straight[-1]["lat"] - straight[0]["lat"]
    assert fast_span >= 0.9 * straight_span

    # The deceleration is present, and did not swallow the straight.
    assert _lines(layers, "geojson_speed_0_30")
    middle = _lines(layers, "geojson_speed_30_50")
    middle_span = max(
        (max(c[1] for c in line) - min(c[1] for c in line) for line in middle),
        default=0.0,
    )
    assert middle_span < 0.2 * straight_span


# --- Thrash, the trap that would make this unshippable -----------------------


def test_speed_hovering_on_a_boundary_does_not_shatter_the_route():
    # 49/51 km/h alternating every fix sits exactly on a band edge.
    track = _track([49 if i % 2 else 51 for i in range(500)], lat_step=0.00005)
    layers = sensor._speed_layers([_journey(track)])

    assert len(_all_lines(layers)) <= const.MAX_SPEED_RUNS
    assert len(json.dumps(layers)) < 16_000


def test_the_payload_stays_bounded_for_a_full_day_of_long_journeys():
    journeys = [
        _journey(
            [
                _wp(51.0 + i + k * 0.0002, 5.0 + (k % 7) * 0.0003, 20 + (k % 5) * 25,
                    t=k * 5)
                for k in range(500)
            ]
        )
        for i in range(15)
    ]
    layers = sensor._speed_layers(journeys)

    # Default separators, as Home Assistant serialises — not compact.
    assert len(json.dumps(layers)) < 16_000
    assert len(_all_lines(layers)) <= const.MAX_SPEED_RUNS


# --- Budget mechanics --------------------------------------------------------

def test_a_starved_run_does_not_return_its_whole_input():
    # _downsample hands back the entire list when the target is below 2.
    track = _track([50] * 200)
    assert len(sensor._render_run(track, 0, 199, quota=1)) <= 2


def test_allocate_respects_the_budget_and_keeps_every_run_drawable():
    quotas = sensor._allocate([100, 50, 10], 40)

    assert sum(quotas) <= 40
    assert all(q >= 2 for q in quotas)
    assert quotas[0] > quotas[2]  # the longest run keeps the most detail


# --- Bucket edges and bad data ----------------------------------------------


def test_band_boundaries_are_half_open():
    assert sensor._speed_bucket(0) == 0
    assert sensor._speed_bucket(29.9) == 0
    assert sensor._speed_bucket(30) == 1
    assert sensor._speed_bucket(50) == 2
    assert sensor._speed_bucket(79.9) == 2
    assert sensor._speed_bucket(80) == 3
    assert sensor._speed_bucket(120) == 4
    assert sensor._speed_bucket(500) == 4
    assert sensor._speed_bucket(-1) == 0  # clamped into the first band


def test_unusable_speeds_are_rejected_not_bucketed():
    assert sensor._speed_bucket(None) is None
    assert sensor._speed_bucket("60") is None
    assert sensor._speed_bucket(True) is None
    assert sensor._speed_bucket(float("nan")) is None


def test_missing_speeds_are_carried_forward():
    track = _track([None, None, 90, 90, 90, None, 90, 90])
    buckets = sensor._bucket_indices(track)

    assert None not in buckets
    assert buckets[0] == buckets[2]  # leading gap takes the first known band
    assert len(set(buckets)) == 1  # the gap in the middle starts no new run


def test_bad_speeds_anywhere_do_not_raise():
    track = _track([None, 50, -5, 10**9, 50, 50, None])
    layers = sensor._speed_layers([_journey(track)])

    assert set(layers) == set(BANDS) | {const.SPEED_POINTS_ATTRIBUTE}


# --- Geometry validity -------------------------------------------------------


def test_journeys_are_never_joined_into_one_line():
    # Two trips 100 km apart, same speed throughout.
    near = _journey(_track([60] * 12))
    far = _journey([_wp(52.0 + i * 0.0003, 6.0, 60, t=i * 10) for i in range(12)])

    layers = sensor._speed_layers([near, far])

    assert len(_lines(layers, "geojson_speed_50_80")) == 2


def test_runs_that_collapse_to_one_position_are_dropped():
    # Both fixes round to the same coordinate at 6 decimals.
    track = [_wp(51.0000001, 5.0, 60, t=0), _wp(51.0000002, 5.0, 60, t=10)]
    layers = sensor._speed_layers([_journey(track)])

    assert _all_lines(layers) == []


def test_a_missing_coordinate_cannot_produce_a_one_point_line():
    track = [
        _wp(51.0, 5.0, 60, t=0),
        {"lat": None, "lon": None, "speed": 60, "dir": 0, "time": 10},
        _wp(51.0006, 5.0, 60, t=20),
    ]
    layers = sensor._speed_layers([_journey(track)])

    for line in _all_lines(layers):
        assert len(line) >= 2


def test_every_band_is_emitted_even_when_unused():
    layers = sensor._speed_layers([_journey(_track([60] * 12))])

    for band in BANDS:
        assert layers[band]["geometry"]["type"] == "MultiLineString"
    assert _lines(layers, "geojson_speed_120_plus") == []


# --- Speed points ------------------------------------------------------------


def test_points_carry_the_speed_and_lon_lat_order():
    track = _track([20] * 12 + [100] * 12)
    layers = sensor._speed_layers([_journey(track)])

    features = layers[const.SPEED_POINTS_ATTRIBUTE]["features"]
    assert len(features) == 2

    speeds = sorted(f["properties"]["speed"] for f in features)
    assert speeds == ["100 km/h", "20 km/h"]

    lon, lat = features[0]["geometry"]["coordinates"]
    assert lon == 5.0 and 51.0 <= lat <= 51.01


def test_point_count_is_capped():
    journeys = [
        _journey(
            [
                _wp(51.0 + i + k * 0.0003, 5.0, 20 + (k // 4 % 5) * 25, t=k * 10)
                for k in range(120)
            ]
        )
        for i in range(10)
    ]
    layers = sensor._speed_layers(journeys)

    assert len(layers[const.SPEED_POINTS_ATTRIBUTE]["features"]) <= const.SPEED_POINTS_MAX


# --- Wiring ------------------------------------------------------------------


class _FakeCoordinator:
    def __init__(self, journeys: list[dict]) -> None:
        self._journeys = journeys

    def get_journeys(self, _eid: int) -> list[dict]:
        return self._journeys

    def get_selected_date(self, _eid: int) -> date:
        return date(2026, 4, 7)

    def get_journeys_on_date(self, _eid: int, target: date) -> list[dict]:
        return [j for j in self._journeys if j["_date"] == target]


def test_both_sensors_expose_the_speed_layers():
    coord = _FakeCoordinator([_journey(_track([20] * 12 + [100] * 12))])

    for attrs in (
        sensor._journey_attrs(coord, 1),
        sensor._journeys_for_date_attrs(coord, 1),
    ):
        for band in BANDS:
            assert band in attrs
        assert const.SPEED_POINTS_ATTRIBUTE in attrs
        assert "geojson" in attrs  # the plain line is untouched


def test_the_plain_geojson_attribute_is_unchanged():
    coord = _FakeCoordinator([_journey(_track([20] * 12 + [100] * 12))])
    geo = sensor._journey_attrs(coord, 1)["geojson"]

    assert geo["type"] == "Feature"
    assert geo["geometry"]["type"] == "LineString"


def test_every_speed_attribute_is_kept_out_of_the_recorder():
    unrecorded = sensor.MiSensor._unrecorded_attributes

    assert const.SPEED_POINTS_ATTRIBUTE in unrecorded
    for band in BANDS:
        assert band in unrecorded


def test_layers_are_cached_between_identical_reads():
    coord = _FakeCoordinator([_journey(_track([20] * 12 + [100] * 12))])

    first = sensor._journey_attrs(coord, 1)["geojson_speed_0_30"]
    second = sensor._journey_attrs(coord, 1)["geojson_speed_0_30"]

    assert first is second  # rebuilt on every state write would be expensive
