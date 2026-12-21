"""Exact, 100% manifold 2D B-rep QR face builder and 3D bit-for-bit verifier."""

from __future__ import annotations

from build123d import Compound, Edge, Face, Vector, Wire


def _signed_area(pts: list[tuple[float, float]]) -> float:
    area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    px, py = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            x_intersect = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_intersect:
                inside = not inside
    return inside


def _simplify_collinear(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    n = len(pts)
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]
        dx1 = p_curr[0] - p_prev[0]
        dy1 = p_curr[1] - p_prev[1]
        dx2 = p_next[0] - p_curr[0]
        dy2 = p_next[1] - p_curr[1]
        if abs(dx1 * dy2 - dy1 * dx2) > 1e-12:
            out.append(p_curr)
    return out


def build_manifold_qr_faces(
    matrix: list[list[bool]],
    module_size: float,
    inset: float,
    center_x: float,
    center_y: float,
    z_height: float,
) -> list[Face]:
    """Build exact, 100% manifold 2D B-rep faces for a QR matrix.

    Each module is subdivided into [inset, m - 2*inset, inset] along X and Y.
    A sub-cell is dark iff all original modules within `inset` of it are dark.
    This merges orthogonal neighbors seamlessly, separates diagonal pinches by
    2*inset (guaranteeing manifold B-rep and zero degree-4 boundary vertices),
    and acts as XY bloom compensation for dark FDM filament.
    """
    n = len(matrix)
    assert all(len(row) == n for row in matrix), "QR matrix must be square"
    assert 0.0 < inset < module_size / 3.0

    def is_dark(r_bot: int, c: int) -> bool:
        if r_bot < 0 or r_bot >= n or c < 0 or c >= n:
            return False
        return matrix[n - 1 - r_bot][c]

    total_size = n * module_size
    x0 = center_x - total_size / 2.0
    y0 = center_y - total_size / 2.0

    def build_ticks(origin: float) -> list[float]:
        ticks = [origin]
        for i in range(n):
            base = origin + i * module_size
            ticks.append(base + inset)
            ticks.append(base + module_size - inset)
            ticks.append(base + module_size)
        return ticks

    xs = build_ticks(x0)
    ys = build_ticks(y0)
    gn = 3 * n

    grid = [[False] * gn for _ in range(gn)]
    for gy in range(gn):
        r, dr = divmod(gy, 3)
        r_neighbors = (r,) if dr == 1 else ((r, r - 1) if dr == 0 else (r, r + 1))
        for gx in range(gn):
            c, dc = divmod(gx, 3)
            c_neighbors = (c,) if dc == 1 else ((c, c - 1) if dc == 0 else (c, c + 1))
            grid[gy][gx] = all(
                is_dark(rn, cn) for rn in r_neighbors for cn in c_neighbors
            )

    def cell(gy: int, gx: int) -> bool:
        return 0 <= gy < gn and 0 <= gx < gn and grid[gy][gx]

    next_vertex: dict[tuple[int, int], tuple[int, int]] = {}
    for gy in range(gn):
        for gx in range(gn):
            if not grid[gy][gx]:
                continue
            if not cell(gy - 1, gx):
                next_vertex[(gx, gy)] = (gx + 1, gy)
            if not cell(gy, gx + 1):
                next_vertex[(gx + 1, gy)] = (gx + 1, gy + 1)
            if not cell(gy + 1, gx):
                next_vertex[(gx + 1, gy + 1)] = (gx, gy + 1)
            if not cell(gy, gx - 1):
                next_vertex[(gx, gy + 1)] = (gx, gy)

    visited: set[tuple[int, int]] = set()
    outer_loops: list[tuple[float, list[tuple[float, float]]]] = []
    hole_loops: list[tuple[float, list[tuple[float, float]]]] = []

    for start in list(next_vertex.keys()):
        if start in visited:
            continue
        loop_idx: list[tuple[int, int]] = []
        curr = start
        while curr not in visited:
            visited.add(curr)
            loop_idx.append(curr)
            curr = next_vertex[curr]
        assert curr == start, "QR boundary loop did not close"
        pts = _simplify_collinear([(xs[ix], ys[iy]) for ix, iy in loop_idx])
        area = _signed_area(pts)
        if area > 0:
            outer_loops.append((area, pts))
        else:
            hole_loops.append((area, pts))

    outer_loops.sort(key=lambda item: item[0])
    holes_for_outer: list[list[list[tuple[float, float]]]] = [
        [] for _ in range(len(outer_loops))
    ]
    for _, hole_pts in hole_loops:
        test_pt = hole_pts[0]
        assigned = False
        for idx, (_, outer_pts) in enumerate(outer_loops):
            if _point_in_polygon(test_pt, outer_pts):
                holes_for_outer[idx].append(hole_pts)
                assigned = True
                break
        assert assigned, "QR hole loop has no enclosing outer loop"

    def make_wire(pts: list[tuple[float, float]]) -> Wire:
        vecs = [Vector(x, y, z_height) for x, y in pts]
        edges = [
            Edge.make_line(vecs[i], vecs[(i + 1) % len(vecs)])
            for i in range(len(vecs))
        ]
        return Wire(edges)

    faces: list[Face] = []
    for idx, (_, outer_pts) in enumerate(outer_loops):
        face = Face(make_wire(outer_pts), [make_wire(h) for h in holes_for_outer[idx]])
        assert face.is_valid, "Generated QR face is invalid"
        faces.append(face)

    return faces


def verify_qr_solids(
    graphics: Compound,
    matrix: list[list[bool]],
    module_size: float,
    qr_center_y: float,
    z_probe: float,
) -> None:
    """Verify every QR module and quiet zone against the generated 3D graphics solids."""
    n = len(matrix)
    qr_size = n * module_size
    x_left = -qr_size / 2.0
    y_top = qr_center_y + qr_size / 2.0

    gfx_entries = [(s, s.bounding_box()) for s in graphics.solids()]

    def graphics_contains(pt: Vector) -> bool:
        for solid, sbb in gfx_entries:
            if (
                sbb.min.X <= pt.X <= sbb.max.X
                and sbb.min.Y <= pt.Y <= sbb.max.Y
                and sbb.min.Z <= pt.Z <= sbb.max.Z
                and solid.is_inside(pt)
            ):
                return True
        return False

    for qx in (x_left - 2.0 * module_size, -x_left + 2.0 * module_size):
        assert not graphics_contains(
            Vector(qx, qr_center_y, z_probe)
        ), "QR horizontal quiet zone is obstructed!"
    for qy in (y_top + 2.0 * module_size, y_top - qr_size - 2.0 * module_size):
        assert not graphics_contains(
            Vector(0.0, qy, z_probe)
        ), "QR vertical quiet zone is obstructed!"

    mismatches = 0
    for r in range(n):
        cy = y_top - (r + 0.5) * module_size
        for c in range(n):
            cx = x_left + (c + 0.5) * module_size
            if graphics_contains(Vector(cx, cy, z_probe)) != matrix[r][c]:
                mismatches += 1
    assert mismatches == 0, f"QR 3D verification failed: {mismatches} mismatched modules"
