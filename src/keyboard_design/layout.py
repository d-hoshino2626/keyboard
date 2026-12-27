"""共通設計データから左右のキー座標(mm)を求め、制約を検証する。"""

import math
from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations

from .schema import Layout, Plate, Side

Point = tuple[float, float]


@dataclass(frozen=True)
class Key:
    """各半分のローカル座標で表したキー。座標系は docs/coordinate_system.md を参照。"""

    id: str
    side: Side
    x: float
    y: float
    width: float  # キーキャップの外形
    height: float
    rotation: float
    matrix: tuple[int, int]
    legend: str

    def corners(self) -> list[Point]:
        c, s = math.cos(math.radians(self.rotation)), math.sin(math.radians(self.rotation))
        hw, hh = self.width / 2, self.height / 2
        return [
            (self.x + dx * c - dy * s, self.y + dx * s + dy * c)
            for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))
        ]


def arc_offset_u(angle_deg: float, step_deg: float) -> Point:
    """A段(0度)のキー中心から見た、同じ列で angle_deg の段にあるキー中心の位置(左手側、u)。

    1u四方の枠を step_deg ずつ回し、隣どうしの内側の角が接するように並べた円弧。
    """
    radius = 0.5 / math.tan(math.radians(step_deg / 2)) + 0.5
    angle = math.radians(angle_deg)
    return radius * (1 - math.cos(angle)), -radius * math.sin(angle)


def _left_keys(layout: Layout) -> list[Key]:
    pitch = layout.pitch_mm
    cap = pitch - layout.keycap_gap_mm
    legends = layout.legends["left"]
    keys = []
    for r, angle in enumerate(layout.row_angles_deg):
        dx, dy = arc_offset_u(angle, layout.row_step_deg)
        present = [(c, col) for c, col in enumerate(layout.columns) if col.rows > r]
        for (c, col), legend in zip(present, legends.main[r], strict=True):
            x, y = (col.x_u + dx) * pitch, (col.y_u + dy) * pitch
            keys.append(Key(f"L_R{r}C{c}", "left", x, y, cap, cap, angle, (r, c), legend))
    for t in layout.thumbs:
        x, y = t.x_u * pitch, t.y_u * pitch
        legend = legends.thumbs[t.id]
        keys.append(Key(f"L_{t.id}", "left", x, y, cap, cap, t.rotation_deg, t.matrix, legend))
    return keys


def build_keys(layout: Layout, side: Side) -> list[Key]:
    left = _left_keys(layout)
    if side == "left":
        return left
    legends = layout.legends["right"]
    # 図の並びは内側が先頭なので、外側から数える左手側とは逆順になる
    texts = [t for row in legends.main for t in reversed(row)]
    texts += [legends.thumbs[t.id] for t in layout.thumbs]
    return [
        replace(k, id="R_" + k.id[2:], side="right", x=-k.x, rotation=-k.rotation, legend=text)
        for k, text in zip(left, texts, strict=True)
    ]


def bounds(keys: list[Key]) -> tuple[float, float, float, float]:
    points = [p for k in keys for p in k.corners()]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def overlap(a: Key, b: Key, tolerance: float = 1e-6) -> bool:
    """回転した長方形どうしの重なりを分離軸定理で判定する。"""
    pa, pb = a.corners(), b.corners()
    for poly in (pa, pb):
        for (x1, y1), (x2, y2) in ((poly[0], poly[1]), (poly[1], poly[2])):
            length = math.hypot(x2 - x1, y2 - y1)
            ax, ay = (x2 - x1) / length, (y2 - y1) / length
            da = [x * ax + y * ay for x, y in pa]
            db = [x * ax + y * ay for x, y in pb]
            if min(max(da), max(db)) - max(min(da), min(db)) <= tolerance:
                return False
    return True


def find_problems(keys: list[Key]) -> list[str]:
    """片側のキーについて、IDとマトリクスの重複、キーキャップの干渉を調べる。"""
    problems = [f"キーIDが重複: {i}" for i, n in Counter(k.id for k in keys).items() if n > 1]
    problems += [
        f"マトリクス位置が重複: {m}" for m, n in Counter(k.matrix for k in keys).items() if n > 1
    ]
    problems += [f"マトリクス位置が負: {k.id} {k.matrix}" for k in keys if min(k.matrix) < 0]
    problems += [f"干渉: {a.id} と {b.id}" for a, b in combinations(keys, 2) if overlap(a, b)]
    return problems


def hole_keys(plate: Plate, keys: list[Key]) -> list[Key]:
    """キーの外形をプレートの穴に置き換える。穴どうしが重なるか接するならエラーにする。"""
    holes = [replace(k, width=plate.hole_mm, height=plate.hole_mm) for k in keys]
    for a, b in combinations(holes, 2):
        if overlap(a, b, tolerance=-1e-6):  # 負の許容値で、接しているだけの場合も含める
            raise ValueError(f"プレートの穴がつながります: {a.id} と {b.id}")
    return holes
