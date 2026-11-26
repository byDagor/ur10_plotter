"""Overpass server fallback in download_graph (monkeypatched; no network)."""

from __future__ import annotations

import networkx as nx
import pytest
from osmnx._errors import InsufficientResponseError, ResponseStatusCodeError

from road_outline_extracter import osm
from road_outline_extracter.models import LatLon

POINTS = [LatLon(39.8505, 2.8012), LatLon(39.8710, 2.7990)]


def _one_way_blocked_graph():
    """3 nodes in a line where a one-way edge blocks a directed start->finish path.

    1 <-> 2 is two-way; 3 -> 2 is one-way, so you can reach 2 from 3 but never 3
    from 1. Directed routing 1->3 fails; undirected it's a clean 1-2-3. Mirrors the
    real Pine Creek Rd (Hoopa) case with no network.
    """
    g = nx.MultiDiGraph(crs="epsg:4326")
    for n, y in ((1, 0.0), (2, 0.01), (3, 0.02)):
        g.add_node(n, x=0.0, y=y)
    g.add_edge(1, 2, length=1113.0, osmid=1)
    g.add_edge(2, 1, length=1113.0, osmid=1)
    g.add_edge(3, 2, length=1113.0, osmid=2)   # one-way 3->2 only
    return g


START, FINISH = LatLon(0.0, 0.0), LatLon(0.02, 0.0)


def test_falls_back_to_next_server_on_connection_error(monkeypatch):
    tried: list[str] = []

    def fake_graph(center, **kwargs):
        url = osm.ox.settings.overpass_url
        tried.append(url)
        if url == osm.OVERPASS_ENDPOINTS[0]:
            raise osm.requests.exceptions.ConnectTimeout("timed out")
        return "GRAPH"

    monkeypatch.setattr(osm.ox, "graph_from_point", fake_graph)
    original = osm.ox.settings.overpass_url

    assert osm.download_graph(POINTS) == "GRAPH"
    assert tried == list(osm.OVERPASS_ENDPOINTS[:2])      # stopped at the first healthy one
    assert osm.ox.settings.overpass_url == original       # global setting restored


def test_falls_back_on_bad_http_status(monkeypatch):
    def fake_graph(center, **kwargs):
        if osm.ox.settings.overpass_url != osm.OVERPASS_ENDPOINTS[-1]:
            raise ResponseStatusCodeError("502 Bad Gateway")
        return "GRAPH"

    monkeypatch.setattr(osm.ox, "graph_from_point", fake_graph)
    assert osm.download_graph(POINTS) == "GRAPH"           # walks all the way to the last


def test_all_servers_down_raises_overpass_unavailable(monkeypatch):
    def fake_graph(center, **kwargs):
        raise osm.requests.exceptions.ConnectTimeout("down")

    monkeypatch.setattr(osm.ox, "graph_from_point", fake_graph)
    original = osm.ox.settings.overpass_url

    with pytest.raises(osm.OverpassUnavailable) as exc:
        osm.download_graph(POINTS)
    assert "overpass-api.de" in str(exc.value)            # names the servers it tried
    assert exc.value.__cause__ is not None                # chains the last real error
    assert osm.ox.settings.overpass_url == original


def test_empty_result_does_not_try_other_mirrors(monkeypatch):
    calls: list[str] = []

    def fake_graph(center, **kwargs):
        calls.append(osm.ox.settings.overpass_url)
        raise InsufficientResponseError("no data in this area")

    monkeypatch.setattr(osm.ox, "graph_from_point", fake_graph)
    original = osm.ox.settings.overpass_url

    with pytest.raises(InsufficientResponseError):         # propagates, not OverpassUnavailable
        osm.download_graph(POINTS)
    assert len(calls) == 1                                 # only the first server was tried
    assert osm.ox.settings.overpass_url == original


def test_first_server_success_uses_default_and_restores(monkeypatch):
    def fake_graph(center, **kwargs):
        assert osm.ox.settings.overpass_url == osm.OVERPASS_ENDPOINTS[0]
        return "GRAPH"

    monkeypatch.setattr(osm.ox, "graph_from_point", fake_graph)
    original = osm.ox.settings.overpass_url
    assert osm.download_graph(POINTS) == "GRAPH"
    assert osm.ox.settings.overpass_url == original


def test_one_way_blocks_directed_routing():
    with pytest.raises(osm.RouteNotFound):
        osm.route_nodes(_one_way_blocked_graph(), START, FINISH)


def test_undirected_routing_ignores_one_way():
    graph = osm.undirected(_one_way_blocked_graph())
    assert not graph.is_directed()
    assert osm.route_nodes(graph, START, FINISH) == [1, 2, 3]


def test_undirected_route_stitches_to_a_line():
    graph = osm.undirected(_one_way_blocked_graph())
    route = osm.route_nodes(graph, START, FINISH)
    line = osm.route_linestring(graph, route)
    assert list(line.coords) == [(0.0, 0.0), (0.0, 0.01), (0.0, 0.02)]
