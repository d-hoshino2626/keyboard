"""共通設計データから左右のキー座標(mm)を求め、制約を検証する。"""

import math
from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations

from .schema import Layout, Side

Point = tuple[float, float]


@dataclass(frozen=True)
class Key:
    """各半分のローカル座標で表したキー。座標系は docs/coordinate_system.md を参照。"""

    id: str
    side: Side
    kind: str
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


def _left_keys(layout: Layout) -> list[Key]:
    pitch, gap = layout.pitch_mm, layout.keycap_gap_mm
    legends = layout.legends["left"]
    keys = [
        Key(
            id=f"L_R{r}C{c}",
            side="left",
            kind="key",
            x=col.x_u * pitch,
            y=(col.y_u + r) * pitch,
            width=pitch - gap,
            height=pitch - gap,
            rotation=0,
            matrix=(r, c),
            legend=legends.main[r][c],
        )
        for r in range(layout.rows)
        for c, col in enumerate(layout.columns)
    ]
    keys += [
        Key(
            id=f"L_{e.id}",
            side="left",
            kind=e.kind,
            x=e.x_u * pitch,
            y=e.y_u * pitch,
            width=e.w_u * pitch - gap,
            height=e.h_u * pitch - gap,
            rotation=e.rotation_deg,
            matrix=e.matrix,
            legend=legends.extras[e.id],
        )
        for e in layout.extras
    ]
    return keys


def build_keys(layout: Layout, side: Side) -> list[Key]:
    left = _left_keys(layout)
    if side == "left":
        return left
    legends = layout.legends["right"]
    n_main = layout.rows * len(layout.columns)
    keys = []
    for i, key in enumerate(left):
        name = key.id.removeprefix("L_")
        if i < n_main:
            r, c = key.matrix
            legend = legends.main[r][len(layout.columns) - 1 - c]  # 図の並びは内側が先頭
        else:
            legend = legends.extras[name]
        keys.append(
            replace(
                key, id=f"R_{name}", side="right", x=-key.x, rotation=-key.rotation, legend=legend
            )
        )
    return keys


def bounds(keys: list[Key]) -> tuple[float, float, float, float]:
    points = [p for k in keys for p in k.corners()]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def overlap(a: Key, b: Key, tolerance: float = 1e-6) -> bool:
    """回転した長方形どうしの重なりを分離軸定理で判定する。

    エンコーダーは円を囲む正方形として扱う(干渉を見落とさない安全側の近似)。
    """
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
