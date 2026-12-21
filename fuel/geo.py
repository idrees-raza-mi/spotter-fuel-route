"""Small, vectorised geometry helpers (numpy only).

Distances are in miles. For short distances (a station to the road, a few miles)
we use a local flat projection around each station; for long distances we use
the haversine formula. Both are far more accurate than the town-centre
position of a station, which is the main error in this project.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_DEGREE = np.pi * EARTH_RADIUS_MILES / 180.0  # ~69.09 miles per degree of latitude


def haversine_miles(lat1, lon1, lat2, lon2) -> np.ndarray:
    """Great-circle distance in miles. Works on scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, dtype=float)) for v in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def cumulative_miles(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Distance from the first point to every point along a polyline."""
    steps = haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
    return np.concatenate(([0.0], np.cumsum(steps)))


def simplify(lat: np.ndarray, lon: np.ndarray, tolerance_miles: float) -> np.ndarray:
    """Douglas-Peucker line simplification. Returns the indices of the points to keep.

    Every removed point is within about `tolerance_miles` of the simplified line.
    Vectorised: instead of recursing one segment at a time, each round splits ALL
    segments that are still too far from the original line (one numpy pass per round),
    and only the points of segments that were just split are checked again.
    """
    n = len(lat)
    if n <= 2:
        return np.arange(n)
    # Flat projection around the middle latitude (accurate to ~10% across the whole USA).
    cos_mid = np.cos(np.radians(float(np.mean(lat))))
    x = np.asarray(lon, dtype=float) * cos_mid * MILES_PER_DEGREE
    y = np.asarray(lat, dtype=float) * MILES_PER_DEGREE
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    active = np.arange(1, n - 1)  # points not kept yet, in segments not finished yet
    while active.size:
        kept = np.flatnonzero(keep)
        seg = (np.cumsum(keep) - 1)[active]  # segment number of each active point
        a, b = kept[seg], kept[seg + 1]
        d = _point_segment_distance(x[active], y[active], x[a], y[a], x[b], y[b])
        new_run = np.empty(len(seg), dtype=bool)
        new_run[0] = True
        new_run[1:] = seg[1:] != seg[:-1]
        run = np.cumsum(new_run) - 1  # active points of one segment form one run
        run_max = np.maximum.reduceat(d, np.flatnonzero(new_run))
        candidates = np.flatnonzero((d == run_max[run]) & (d > tolerance_miles))
        if candidates.size == 0:
            break
        first = np.empty(len(candidates), dtype=bool)  # first farthest point of each run
        first[0] = True
        first[1:] = run[candidates[1:]] != run[candidates[:-1]]
        split_at = candidates[first]
        keep[active[split_at]] = True
        still = np.zeros(len(run_max), dtype=bool)
        still[run[split_at]] = True
        mask = still[run]
        mask[split_at] = False
        active = active[mask]
    return np.flatnonzero(keep)


def _point_segment_distance(px, py, ax, ay, bx, by) -> np.ndarray:
    """Distance from points P to segment AB (all arrays broadcast)."""
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.where(length2 > 0, ((px - ax) * dx + (py - ay) * dy) / np.where(length2 > 0, length2, 1), 0.0)
    t = np.clip(t, 0.0, 1.0)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


@dataclass(frozen=True, slots=True)
class CorridorMatch:
    """Stations close to the route. Arrays are aligned and sorted by mile marker."""

    station_index: np.ndarray  # index into the station table
    offset_miles: np.ndarray  # straight-line distance from the station to the route
    mile_marker: np.ndarray  # distance along the route to the closest point


def stations_near_route(
    route_lat: np.ndarray,
    route_lon: np.ndarray,
    route_miles: np.ndarray,
    station_lat: np.ndarray,
    station_lon: np.ndarray,
    corridor_miles: float,
    piece_size: int = 256,
) -> CorridorMatch:
    """Find stations within `corridor_miles` of the route, and where along the route they are.

    1. Keep only stations inside the route's bounding box (+ corridor).
    2. Walk the route in pieces of `piece_size` segments. For each piece, take the
       stations inside the piece's own box and compute the exact distance from each
       station to each segment (one numpy broadcast, no Python loop per station).
    3. A station keeps its closest segment; its mile marker is the distance along
       the route to the closest point on that segment.
    """
    empty = CorridorMatch(np.array([], dtype=int), np.array([]), np.array([]))
    if len(route_lat) < 2 or len(station_lat) == 0:
        return empty

    margin_lat = corridor_miles / MILES_PER_DEGREE
    max_abs_lat = min(float(np.max(np.abs(route_lat))) + margin_lat, 89.0)
    margin_lon = corridor_miles / (MILES_PER_DEGREE * np.cos(np.radians(max_abs_lat)))

    in_box = (
        (station_lat >= route_lat.min() - margin_lat)
        & (station_lat <= route_lat.max() + margin_lat)
        & (station_lon >= route_lon.min() - margin_lon)
        & (station_lon <= route_lon.max() + margin_lon)
    )
    candidates = np.flatnonzero(in_box)
    if len(candidates) == 0:
        return empty
    c_lat, c_lon = station_lat[candidates], station_lon[candidates]
    c_cos = np.cos(np.radians(c_lat))

    best_dist = np.full(len(candidates), np.inf)
    best_mile = np.zeros(len(candidates))
    seg_miles = np.diff(route_miles)
    n_segments = len(route_lat) - 1

    for start in range(0, n_segments, piece_size):
        stop = min(start + piece_size, n_segments)
        p_lat = route_lat[start : stop + 1]
        p_lon = route_lon[start : stop + 1]
        near = np.flatnonzero(
            (c_lat >= p_lat.min() - margin_lat)
            & (c_lat <= p_lat.max() + margin_lat)
            & (c_lon >= p_lon.min() - margin_lon)
            & (c_lon <= p_lon.max() + margin_lon)
        )
        if len(near) == 0:
            continue
        # Local flat coordinates (miles) with each station at (0, 0): rows = stations, cols = segments.
        s_lat = c_lat[near][:, None]
        s_lon = c_lon[near][:, None]
        s_cos = c_cos[near][:, None]
        ax = (p_lon[:-1][None, :] - s_lon) * s_cos * MILES_PER_DEGREE
        ay = (p_lat[:-1][None, :] - s_lat) * MILES_PER_DEGREE
        bx = (p_lon[1:][None, :] - s_lon) * s_cos * MILES_PER_DEGREE
        by = (p_lat[1:][None, :] - s_lat) * MILES_PER_DEGREE
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        safe = np.where(length2 > 0, length2, 1.0)
        t = np.clip(np.where(length2 > 0, -(ax * dx + ay * dy) / safe, 0.0), 0.0, 1.0)
        dist = np.hypot(ax + t * dx, ay + t * dy)

        col = np.argmin(dist, axis=1)
        rows = np.arange(len(near))
        d_min = dist[rows, col]
        seg = start + col
        mile = route_miles[seg] + t[rows, col] * seg_miles[seg]

        better = d_min < best_dist[near]
        best_dist[near[better]] = d_min[better]
        best_mile[near[better]] = mile[better]

    inside = best_dist <= corridor_miles
    order = np.argsort(best_mile[inside], kind="stable")
    return CorridorMatch(
        station_index=candidates[inside][order],
        offset_miles=best_dist[inside][order],
        mile_marker=best_mile[inside][order],
    )


class Boundary:
    """'Is this point in the USA?' using the Census outline (50 states + DC).

    Even-odd ray casting over all ring edges at once, plus a small tolerance so a
    point on the coast is not rejected because the outline is simplified.
    """

    def __init__(self, rings: list[list[tuple[float, float]]]):
        x1, y1, x2, y2 = [], [], [], []
        for ring in rings:
            pts = np.asarray(ring, dtype=float)  # (lon, lat)
            if len(pts) < 3:
                continue
            if not np.allclose(pts[0], pts[-1]):
                pts = np.vstack([pts, pts[:1]])
            x1.append(pts[:-1, 0])
            y1.append(pts[:-1, 1])
            x2.append(pts[1:, 0])
            y2.append(pts[1:, 1])
        self.x1 = np.concatenate(x1)
        self.y1 = np.concatenate(y1)
        self.x2 = np.concatenate(x2)
        self.y2 = np.concatenate(y2)

    def contains(self, lat: float, lon: float, tolerance_miles: float = 0.0) -> bool:
        crosses = (self.y1 > lat) != (self.y2 > lat)
        with np.errstate(invalid="ignore", divide="ignore"):
            x_at = self.x1 + (lat - self.y1) * (self.x2 - self.x1) / (self.y2 - self.y1)
        if int(np.count_nonzero(crosses & (lon < x_at))) % 2 == 1:
            return True
        return tolerance_miles > 0 and self.distance_miles(lat, lon) <= tolerance_miles

    def distance_miles(self, lat: float, lon: float) -> float:
        cos_lat = np.cos(np.radians(lat))
        ax = (self.x1 - lon) * cos_lat * MILES_PER_DEGREE
        ay = (self.y1 - lat) * MILES_PER_DEGREE
        bx = (self.x2 - lon) * cos_lat * MILES_PER_DEGREE
        by = (self.y2 - lat) * MILES_PER_DEGREE
        return float(np.min(_point_segment_distance(0.0, 0.0, ax, ay, bx, by)))
