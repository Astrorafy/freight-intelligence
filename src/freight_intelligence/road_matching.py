"""Conservative geometry tests for corridor road evidence."""

from math import acos, degrees, hypot
from unicodedata import normalize

from shapely.ops import linemerge


def segment_contact(route, road, overlap, characteristic):
    """Return sustained tight overlap and a reason if a record is likely off-path."""
    intersection = route.intersection(road.buffer(4, cap_style="flat"))
    components = list(intersection.geoms) if hasattr(intersection, "geoms") else [intersection]
    lines = [item for item in components if item.geom_type == "LineString" and item.length > 0]
    if len(lines) > 1:
        merged = linemerge(lines)
        lines = list(merged.geoms) if merged.geom_type == "MultiLineString" else [merged]
    sustained = max((line.length for line in lines), default=0.0)
    if road.geom_type != "LineString" or road.length < 30 or not overlap:
        return sustained, None

    kind = "".join(char for char in normalize("NFKD", str(characteristic or "").casefold()) if char.isascii())
    # Short proximity to specialty connectors on an otherwise straight trace.
    if kind in ("demi-tour non-autorise", "parc routier") and sustained < 20 and overlap < road.length * .6:
        closest = route.project(road.interpolate(.5, normalized=True))
        if 25 <= closest <= route.length - 25:
            before = direction(route, closest - 15, 10)
            after = direction(route, closest + 15, 10)
            if angle(before, after) < 15:
                return sustained, "Near a U-turn or road-park link without sustained travel along it."

    if route.crosses(road) and sustained < 15 and overlap < road.length * .6:
        crossing = route.intersection(road)
        if crossing.geom_type == "Point":
            a, b = route.project(crossing), road.project(crossing)
            crossing_angle = angle(direction(route, a, 8), direction(road, b, 8))
            if 35 <= crossing_angle <= 145:
                return sustained, "Crosses the link at an angle with only brief close overlap."
    return sustained, None


def direction(line, center, delta):
    a = line.interpolate(max(0, center - delta))
    b = line.interpolate(min(line.length, center + delta))
    return b.x - a.x, b.y - a.y


def angle(a, b):
    length = hypot(*a) * hypot(*b)
    if not length:
        return 0
    cosine = (a[0] * b[0] + a[1] * b[1]) / length
    return degrees(acos(max(-1, min(1, cosine))))
