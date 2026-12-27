"""キー穴を開けたプレートの3Dモデルを作る。"""

from io import BytesIO

from build123d import (
    Align,
    BuildPart,
    BuildSketch,
    Kind,
    Locations,
    Mode,
    Part,
    Rectangle,
    Vertex,
    export_step,
    extrude,
    make_hull,
    offset,
)

from .layout import Key, hole_keys
from .schema import Plate


def build_plate(plate: Plate, keys: list[Key]) -> Part:
    """真上から見た配置のまま、下面をz=0に置く。

    外周は、すべての穴を囲む凸形状を margin_mm だけ広げたもの。
    設計座標はyが手前向き、CADはyが奥向きなので、yと回転の符号を反転する。
    """
    holes = hole_keys(plate, keys)
    with BuildPart() as part:
        with BuildSketch():
            make_hull(Vertex(x, -y) for k in holes for x, y in k.corners())
            offset(amount=plate.margin_mm, kind=Kind.ARC)
            for k in holes:
                with Locations((k.x, -k.y)):
                    Rectangle(
                        k.width,
                        k.height,
                        rotation=-k.rotation,
                        align=(Align.CENTER, Align.CENTER),
                        mode=Mode.SUBTRACT,
                    )
        extrude(amount=plate.thickness_mm)
    return part.part


def step_bytes(part: Part, label: str) -> bytes:
    part.label = label
    buffer = BytesIO()
    try:
        # 同じ設計から同じファイルができるように、日時は固定する
        export_step(part, buffer, timestamp="2000-01-01T00:00:00")
    except RuntimeError as e:
        raise ValueError(f"{label}: STEPを書き出せませんでした: {e}") from e
    return buffer.getvalue()
