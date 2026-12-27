"""スイッチ穴を開けたプレートの3Dモデルを作る。"""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from build123d import (
    Box,
    BuildPart,
    BuildSketch,
    Kind,
    Part,
    Pos,
    Rot,
    Solid,
    Vertex,
    export_step,
    extrude,
    import_step,
    make_hull,
    offset,
)

from .layout import Key, hole_keys
from .schema import Plate

TOLERANCE_MM = 1e-6  # 計算の丸め誤差だけを許す


@dataclass(frozen=True)
class SwitchHole:
    """1キー分のくり抜く立体。上面の開口の中心がx = y = 0、プレートの下面がz = 0。"""

    void: Solid
    width: float  # 中心から対称にとった、穴全体が入る大きさ(干渉検査では安全側になる)
    height: float
    depth: float  # 板厚
    opening: tuple[float, float]  # スイッチが入る上面の開口の実寸


def load_switch_hole(plate: Plate, root: Path) -> SwitchHole:
    """穴の開いたブロックのSTEPから、くり抜く立体を取り出す。"""
    path = root / plate.switch_hole.file
    if not path.is_file():
        raise ValueError(f"スイッチ穴のSTEPがありません: {path}")
    solids = import_step(path).solids()
    if len(solids) != 1 or not solids[0].is_valid:
        raise ValueError(f"{path}: 正しい立体が1つだけ入ったSTEPにしてください")
    block = Rot(*plate.switch_hole.rotation_deg) * solids[0]
    box = block.bounding_box()
    if abs(box.size.Z - plate.thickness_mm) > TOLERANCE_MM:
        raise ValueError(
            f"thickness_mm({plate.thickness_mm})とスイッチ穴の厚み({box.size.Z:.6g})が違います"
        )
    voids = (Pos(*box.center()) * Box(*box.size) - block).solids()
    if len(voids) != 1:
        raise ValueError(f"{path}: 穴はつながった1つの空間にしてください")
    hole = voids[0].bounding_box()
    if hole.min.Z - box.min.Z > TOLERANCE_MM or box.max.Z - hole.max.Z > TOLERANCE_MM:
        raise ValueError(f"{path}: 穴が上下に貫通していません")
    # 角の欠けや開いた側面があると、外形との差が穴ではなくなる
    if min(hole.min.X - box.min.X, box.max.X - hole.max.X) < 1e-3 or (
        min(hole.min.Y - box.min.Y, box.max.Y - hole.max.Y) < 1e-3
    ):
        raise ValueError(f"{path}: 穴の周りが直方体の壁で囲まれていません")
    # 端子用の逃げが張り出していても、スイッチが入る上面の開口をキーの中心に合わせる
    top = [f for f in voids[0].faces() if f.bounding_box().min.Z > box.max.Z - TOLERANCE_MM]
    if len(top) != 1:
        raise ValueError(f"{path}: 上面の開口が1つではありません(上下が逆の可能性があります)")
    opening = top[0].bounding_box()
    center = opening.center()
    void = Pos(-center.X, -center.Y, -box.min.Z) * voids[0]
    width = 2 * max(center.X - hole.min.X, hole.max.X - center.X)
    height = 2 * max(center.Y - hole.min.Y, hole.max.Y - center.Y)
    return SwitchHole(void, width, height, box.size.Z, (opening.size.X, opening.size.Y))


def build_plate(plate: Plate, hole: SwitchHole, keys: list[Key]) -> Part:
    """真上(キーキャップ側)から見た配置のまま、下面をz = 0に置く。

    外周は、すべての穴を囲む凸形状を margin_mm だけ広げたもの。
    設計座標はyが手前向き、CADはyが奥向きなので、yと回転の符号を反転する。
    スイッチは左右で同じ部品なので、右手側でも穴の形は鏡像にせず回転だけで置く。
    """
    holes = hole_keys(keys, hole.width, hole.height)
    with BuildPart() as part:
        with BuildSketch():
            make_hull(Vertex(x, -y) for k in holes for x, y in k.corners())
            offset(amount=plate.margin_mm, kind=Kind.ARC)
        extrude(amount=hole.depth)  # 穴と厚みを揃え、上面に薄い膜を残さない
    result = part.part - [Pos(k.x, -k.y) * Rot(0, 0, -k.rotation) * hole.void for k in keys]
    solids = result.solids()
    if len(solids) != 1 or not solids[0].is_valid:
        raise ValueError("プレートを1つの正しい立体にできませんでした")
    return Part() + solids[0]


def step_bytes(part: Part, label: str) -> bytes:
    part.label = label
    buffer = BytesIO()
    try:
        # 同じ設計から同じファイルができるように、日時は固定する
        export_step(part, buffer, timestamp="2000-01-01T00:00:00")
    except RuntimeError as e:
        raise ValueError(f"{label}: STEPを書き出せませんでした: {e}") from e
    return buffer.getvalue()
