"""
Solids for plot scenes, so a chart can show almost any object, not only the ready-made round shapes:

- regular polyhedra: `tetrahedron`, `octahedron`, `icosahedron`, `dodecahedron` (`r=` is the radius of the ball they fit in);
- `pyramid: n=4, r=1, h=2` and `prism: n=6, r=1, h=2`, with a base of n sides;
- `polyhedron: (0,0,0) (2,0,0) (0,2,0) (0,0,2)`: the convex solid around the points (its hull);
- `mesh: (0,0,0) (1,0,0) (1,1,0) (0,1,0) (0.5,0.5,1) | 0 1 4, 1 2 4, 2 3 4, 3 0 4, 0 1 2 3`: any surface, with the
  faces given as vertex numbers (counted from 0), for shapes that are not convex;
- `polygon: (0,0) (2,0) (1,1.5)`: a closed outline; `line: (0,0,0) (1,2,3) (2,0,1)`: an open path.

Pure Python, the same code in KLLM (kllm/core/solids.py) and Kepler (src/skills/plot/solids.py).
"""
import math
import re
from itertools import combinations
from typing import Callable, Dict, List, Optional, Sequence, Tuple

Point = Tuple[float, ...]
Point3 = Tuple[float, float, float]
Grid = List[List[Optional[Point3]]]

MAX_FACES = 400
MAX_VERTICES = 200

# Names a scene line can start with (English and Portuguese), and the shape each one means
WORDS = (r"tetrahedron|tetraedro|octahedron|octaedro|icosahedron|icosaedro|dodecahedron|dodecaedro|pyramid|piramide|"
         r"prism|prisma|polyhedron|poliedro")
NAMES = {"tetraedro": "tetrahedron", "octaedro": "octahedron", "icosaedro": "icosahedron", "dodecaedro": "dodecahedron",
         "piramide": "pyramid", "prisma": "prism", "poliedro": "polyhedron"}
# Lines with their own coordinates: "polyhedron: (0,0,0) (1,0,0) ...", "mesh: ... | 0 1 2", "polygon: ...", "line: ..."
FREE = re.compile(r"^\s*(?P<kind>polyhedron|poliedro|hull|mesh|malha|polygon|poligono|polyline|line|linha|segment|segmento|path|caminho)s?"
                  r"\s*[:=]?\s*(?P<body>[\[(].*)$", re.I)
FREE_NAMES = {"poliedro": "polyhedron", "hull": "polyhedron", "malha": "mesh", "poligono": "polygon", "polyline": "line",
              "linha": "line", "segment": "line", "segmento": "line", "path": "line", "caminho": "line"}

_PHI = (1 + 5 ** 0.5) / 2
REGULAR: Dict[str, List[Point3]] = {
    "tetrahedron": [(1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1)],
    "octahedron": [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)],
    "icosahedron": [p for a in (-1, 1) for b in (-_PHI, _PHI) for p in ((a, b, 0), (0, a, b), (b, 0, a))],
    "dodecahedron": ([(a, b, c) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]
                     + [p for a in (-1 / _PHI, 1 / _PHI) for b in (-_PHI, _PHI) for p in ((0, a, b), (a, b, 0), (b, 0, a))]),
}


class SolidError(ValueError):
    """The line does not describe a solid that can be drawn."""


def _sub(a: Sequence[float], b: Sequence[float]) -> Point3:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> Point3:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def hull_faces(points: Sequence[Point3]) -> List[List[int]]:
    """Faces of the convex solid around the points, each one a polygon of vertex numbers in order around it."""
    if len(points) < 4:
        raise SolidError("a solid needs at least 4 points that are not on one plane")
    size = max(max(abs(c) for c in p) for p in points) or 1.0
    eps = 1e-7 * size
    planes: List[Tuple[Point3, float, set]] = []
    for i, j, k in combinations(range(len(points)), 3):
        normal = _cross(_sub(points[j], points[i]), _sub(points[k], points[i]))
        length = math.sqrt(_dot(normal, normal))
        if length < eps * size:
            continue
        normal = (normal[0] / length, normal[1] / length, normal[2] / length)
        offset = _dot(normal, points[i])
        sides = [_dot(normal, p) - offset for p in points]
        if all(abs(s) <= eps for s in sides):
            raise SolidError("the points are all on one plane: use polygon for a flat shape")
        if all(s <= eps for s in sides):
            pass
        elif all(s >= -eps for s in sides):
            normal, offset = (-normal[0], -normal[1], -normal[2]), -offset
        else:
            continue
        on_plane = {n for n, p in enumerate(points) if abs(_dot(normal, p) - offset) <= eps}
        if not any(_dot(normal, n2) > 1 - 1e-9 and abs(o2 - offset) <= eps for n2, o2, _s in planes):
            planes.append((normal, offset, on_plane))
    if not planes:
        raise SolidError("the points are all on one plane: use polygon for a flat shape")
    faces = []
    for normal, _offset, members in planes:
        ids = sorted(members)
        center = [sum(points[n][k] for n in ids) / len(ids) for k in range(3)]
        # Order the face's corners by angle around its center, in the face's own plane
        axis_u = _sub(points[ids[0]], center)
        length = math.sqrt(_dot(axis_u, axis_u)) or 1.0
        axis_u = (axis_u[0] / length, axis_u[1] / length, axis_u[2] / length)
        axis_v = _cross(normal, axis_u)
        ids.sort(key=lambda n: math.atan2(_dot(_sub(points[n], center), axis_v), _dot(_sub(points[n], center), axis_u)))
        faces.append(ids)
    return faces


def triangle(a: Point3, b: Point3, c: Point3) -> Callable[[int, int], Grid]:
    """A flat triangle as a mesh: s goes from corner a to the edge b-c, w slides along that edge."""
    def make(columns: int, rows: int) -> Grid:
        grid: Grid = []
        for j in range(rows):
            w = j / (rows - 1)
            row = []
            for i in range(columns):
                s = i / (columns - 1)
                row.append(tuple(a[k] + s * (b[k] - a[k]) + s * w * (c[k] - b[k]) for k in range(3)))  # type: ignore[misc]
            grid.append(row)
        return grid
    return make


def triangles(points: Sequence[Point3], faces: Sequence[Sequence[int]]) -> List[Tuple[Point3, Point3, Point3]]:
    """Faces with any number of corners, split into triangles (a fan from the first corner)."""
    out = []
    for face in faces[:MAX_FACES]:
        if len(face) < 3:
            raise SolidError("a face needs at least 3 vertices")
        for n in face:
            if not 0 <= n < len(points):
                raise SolidError(f"there is no vertex {n} (vertices are counted from 0 to {len(points) - 1})")
        for k in range(1, len(face) - 1):
            out.append((points[face[0]], points[face[k]], points[face[k + 1]]))
    return out


def solid(name: str, radius: float, sides: int = 4, height: Optional[float] = None) -> Tuple[List[Point3], List[List[int]]]:
    """Vertices and faces of a named solid centered on the origin, fitting a ball of the given radius."""
    if name in REGULAR:
        base = REGULAR[name]
        scale = radius / max(math.sqrt(_dot(p, p)) for p in base)
        points = [(x * scale, y * scale, z * scale) for x, y, z in base]
        return points, hull_faces(points)
    sides = max(3, min(int(round(sides)), 64))
    h = height if height is not None else 2 * radius
    ring = [(radius * math.cos(2 * math.pi * k / sides + math.pi / sides), radius * math.sin(2 * math.pi * k / sides + math.pi / sides))
            for k in range(sides)]
    if name == "pyramid":
        points = [(x, y, -h / 2) for x, y in ring] + [(0.0, 0.0, h / 2)]
        faces = [list(range(sides))] + [[k, (k + 1) % sides, sides] for k in range(sides)]
        return points, faces
    if name == "prism":
        points = [(x, y, -h / 2) for x, y in ring] + [(x, y, h / 2) for x, y in ring]
        faces = [list(range(sides)), list(range(sides, 2 * sides))]
        faces += [[k, (k + 1) % sides, sides + (k + 1) % sides, sides + k] for k in range(sides)]
        return points, faces
    raise SolidError(f"unknown solid '{name}'")


def parse_points(text: str, number: Callable[[str], float]) -> List[Point]:
    """'(0, 0, 0) (1, 0, 2)' or '[0,0,0], [1,0,2]' -> [(0, 0, 0), (1, 0, 2)]; every point with the same 2 or 3 coordinates."""
    groups = re.findall(r"[\[(]([^\[\]()]*)[\])]", text)
    if not groups:
        raise SolidError("write the points like (0, 0, 0) (1, 0, 2)")
    points = []
    for group in groups[:MAX_VERTICES]:
        values = [v for v in re.split(r"\s*[,;]\s*|\s+", group.strip()) if v]
        if len(values) not in (2, 3):
            raise SolidError(f"'({group})' is not a point: use 2 or 3 numbers")
        points.append(tuple(number(v) for v in values))
    if len({len(p) for p in points}) > 1:
        raise SolidError("mix of 2D and 3D points: give every point the same number of coordinates")
    return points


def parse_faces(text: str) -> List[List[int]]:
    """'0 1 2, 0 2 3' or '(0,1,2) (0,2,3)' -> [[0, 1, 2], [0, 2, 3]]."""
    groups = re.findall(r"[\[(]([^\[\]()]*)[\])]", text) or re.split(r"\s*[;,]\s*(?=\d+\s+\d)|\s*;\s*", text.strip())
    faces = []
    for group in groups:
        ids = [int(v) for v in re.findall(r"\d+", group)]
        if ids:
            faces.append(ids)
    if not faces:
        raise SolidError("write the faces as vertex numbers, like 0 1 2, 0 2 3")
    return faces
