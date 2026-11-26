"""The label's coordinates row: start point only, in degrees-minutes-seconds."""

from __future__ import annotations

from road_outline_extracter import label
from road_outline_extracter.models import LabelConfig, LatLon, RoadMetadata


def test_format_dms_northwest():
    # Lick Observatory, Mount Hamilton CA.
    assert label.format_dms(LatLon(37.3415325, -121.6429004)) == "37°20'29.5\"N 121°38'34.4\"W"


def test_format_dms_southeast():
    assert label.format_dms(LatLon(-33.8568, 151.2153)) == "33°51'24.5\"S 151°12'55.1\"E"


def test_format_dms_zero_is_north_east():
    assert label.format_dms(LatLon(0.0, 0.0)) == "0°0'0.0\"N 0°0'0.0\"E"


def test_format_dms_rounding_carries_into_minutes_and_degrees():
    # 10°59'59.96" rounds up to 60.0", which must roll over to 11°0'0.0".
    assert label.format_dms(LatLon(10 + 59 / 60 + 59.96 / 3600, 0.0)) == "11°0'0.0\"N 0°0'0.0\"E"


def test_row_shows_start_only():
    meta = RoadMetadata(start=LatLon(37.3415325, -121.6429004),
                        finish=LatLon(37.3225748, -121.6691500))
    cfg = LabelConfig(enabled=True, show_coords=True, show_name=False, show_date=False)
    rows = label.build_rows(meta, None, cfg)
    assert [r.text for r in rows] == ["37°20'29.5\"N 121°38'34.4\"W"]


def test_row_needs_only_a_start():
    meta = RoadMetadata(start=LatLon(37.3415325, -121.6429004))   # no finish
    cfg = LabelConfig(enabled=True, show_coords=True, show_name=False, show_date=False)
    assert len(label.build_rows(meta, None, cfg)) == 1


def test_body_row_order_is_date_coords_name_address():
    meta = RoadMetadata(
        real_name="Mount Hamilton Road", address="Santa Clara County, California",
        date_first_skated="2021-06-01", start=LatLon(37.3415325, -121.6429004))
    cfg = LabelConfig(enabled=True, show_name=True, show_address=True,
                      show_coords=True, show_date=True)
    rows = [r.text for r in label.build_rows(meta, None, cfg)]
    assert rows == [
        "2021-06-01",
        "37°20'29.5\"N 121°38'34.4\"W",
        "Mount Hamilton Road",
        "Santa Clara County, California",
    ]


def _road(length_m=2345.0):
    from shapely.geometry import LineString

    from road_outline_extracter.models import ExtractedRoad

    return ExtractedRoad(
        line_wgs84=LineString([(0, 0), (0.01, 0.01)]),
        line_utm=LineString([(0, 0), (1000, 1000)]),
        utm_epsg=32610, length_m=length_m)


def test_distance_shares_the_coordinates_line():
    meta = RoadMetadata(real_name="Mount Hamilton Road", date_first_skated="2021-06-01",
                        start=LatLon(37.3415325, -121.6429004))
    cfg = LabelConfig(enabled=True, show_name=True, show_coords=True, show_date=True,
                      show_distance=True)
    rows = [r.text for r in label.build_rows(meta, _road(), cfg)]
    assert rows == [
        "2021-06-01",
        "37°20'29.5\"N 121°38'34.4\"W | 2.3 km / 1.5 mi",   # coords + distance, one row
        "Mount Hamilton Road",
    ]


def test_distance_stands_alone_without_coords():
    meta = RoadMetadata(start=LatLon(37.3415325, -121.6429004))
    cfg = LabelConfig(enabled=True, show_name=False, show_date=False,
                      show_coords=False, show_distance=True)
    assert [r.text for r in label.build_rows(meta, _road(), cfg)] == ["2.3 km / 1.5 mi"]


def test_coords_stand_alone_without_distance():
    meta = RoadMetadata(start=LatLon(37.3415325, -121.6429004))
    cfg = LabelConfig(enabled=True, show_name=False, show_date=False,
                      show_coords=True, show_distance=False)
    assert [r.text for r in label.build_rows(meta, _road(), cfg)] == \
        ["37°20'29.5\"N 121°38'34.4\"W"]
