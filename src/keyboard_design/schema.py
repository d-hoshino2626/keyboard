"""config/ のYAMLを検証するスキーマ。"""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, Strict, model_validator

Side = Literal["left", "right"]
# 真偽値や文字列を数値に変換しない(YAMLの書き間違いを見逃さないため)
Number = Annotated[float, Strict()]
Integer = Annotated[int, Strict()]
HOME_ROW = 2  # A段。数字段、Q段の次
SIDES: tuple[Side, ...] = ("left", "right")


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Split(Model):
    link: Literal["ble"]
    central: Side


class Keyboard(Model):
    name: str = Field(pattern=r"^[a-z0-9-]+$")
    mcu: Literal["seeed_xiao_nrf52840_plus"]
    firmware: Literal["zmk"]
    split: Split
    host_connections: list[Literal["ble", "usb"]]

    @model_validator(mode="after")
    def check(self) -> "Keyboard":
        if "ble" not in self.host_connections:
            raise ValueError("host_connections には基本方針の ble が必要です")
        return self


class Column(Model):
    name: str
    x_u: Number
    y_u: Number
    rows: Integer = Field(gt=0)


class Thumb(Model):
    id: str = Field(pattern=r"^T[0-9]+$")  # 主要部のID(R0C0など)と区別する
    x_u: Number
    y_u: Number
    rotation_deg: Number
    matrix: tuple[Integer, Integer]


class Legends(Model):
    main: list[list[str]]
    thumbs: dict[str, str]


class Layout(Model):
    pitch_mm: Number = Field(gt=0)
    keycap_gap_mm: Number = Field(ge=0)
    row_angles_deg: list[Number] = Field(min_length=HOME_ROW + 1)
    columns: list[Column] = Field(min_length=1)
    thumbs: list[Thumb]
    legends: dict[Side, Legends]

    @property
    def row_step_deg(self) -> float:
        return self.row_angles_deg[0] - self.row_angles_deg[1]

    @model_validator(mode="after")
    def check(self) -> "Layout":
        if self.keycap_gap_mm >= self.pitch_mm:
            raise ValueError("keycap_gap_mm は pitch_mm より小さくしてください")
        angles = self.row_angles_deg
        steps = [a - b for a, b in zip(angles, angles[1:], strict=False)]
        if self.row_step_deg <= 0 or any(abs(s - self.row_step_deg) > 1e-9 for s in steps):
            raise ValueError("row_angles_deg は奥から順に、同じ角度ずつ小さくしてください")
        if angles[HOME_ROW] != 0 or max(map(abs, angles)) >= 90:
            raise ValueError("row_angles_deg は3番目(A段)を0、全体を±90度未満にしてください")
        xs = [c.x_u for c in self.columns]
        if any(a >= b for a, b in zip(xs, xs[1:], strict=False)):
            raise ValueError("columns は x_u の小さい順(外側から内側)に並べてください")
        counts = [c.rows for c in self.columns]
        if max(counts) != len(angles):
            raise ValueError("columns の最大の rows と row_angles_deg の数を同じにしてください")
        thumb_ids = {k.id for k in self.thumbs}
        shape = [sum(n > r for n in counts) for r in range(len(angles))]
        for side in SIDES:
            if side not in self.legends:
                raise ValueError(f"legends.{side} がありません")
            legends = self.legends[side]
            if [len(row) for row in legends.main] != shape:
                raise ValueError(f"legends.{side}.main の各段の数が {shape} でない")
            for text in [t for row in legends.main for t in row] + list(legends.thumbs.values()):
                if not (text.isascii() and text.isprintable()):
                    raise ValueError(
                        f"刻印 {text!r}: 印刷用PDFで表示できる英数字と記号だけ使えます"
                    )
            if set(legends.thumbs) != thumb_ids:
                raise ValueError(f"legends.{side}.thumbs のIDが thumbs と一致しない")
        return self


class SwitchHoleFile(Model):
    file: str
    rotation_deg: tuple[Number, Number, Number]


class Plate(Model):
    thickness_mm: Number = Field(gt=0)
    margin_mm: Number = Field(gt=0)
    switch_hole: SwitchHoleFile


# XIAO nRF52840 Plusの端子とnRF52840のピン(出典は docs/technical_research.md)。
# 次のピンは割り当てられないように含めない
# - D14、D15: NFC端子。GPIOにするにはファームウェアの設定が必要で、まだ対応していない
# - D16: バッテリー電圧の測定専用
XIAO_PLUS_GPIO = {
    "D0": "P0.02",
    "D1": "P0.03",
    "D2": "P0.28",
    "D3": "P0.29",
    "D4": "P0.04",
    "D5": "P0.05",
    "D6": "P1.11",
    "D7": "P1.12",
    "D8": "P1.13",
    "D9": "P1.14",
    "D10": "P1.15",
    "D11": "P0.15",
    "D12": "P0.19",
    "D13": "P1.01",
    "D17": "P1.03",
    "D18": "P1.05",
    "D19": "P1.07",
}


class Matrix(Model):
    columns: list[str] = Field(min_length=1)
    rows: list[str] = Field(min_length=1)
    diode_direction: Literal["col2row", "row2col"]

    @model_validator(mode="after")
    def check(self) -> "Matrix":
        pins = self.columns + self.rows
        for pin in pins:
            if pin not in XIAO_PLUS_GPIO:
                raise ValueError(f"{pin} はキーマトリクスに使えないピンです")
            if pins.count(pin) > 1:
                raise ValueError(f"{pin} が重複しています")
        return self


class Pcb(Model):
    thickness_mm: Number = Field(gt=0)
    plate_to_pcb_mm: Number = Field(gt=0)


class Electronics(Model):
    matrix: Matrix


class Design(Model):
    keyboard: Keyboard
    layout: Layout
    plate: Plate
    electronics: Electronics
    pcb: Pcb

    @model_validator(mode="after")
    def check(self) -> "Design":
        """キーの [行, 列] の範囲と、割り当てたピンの数を照合する。"""
        layout, matrix = self.layout, self.electronics.matrix
        used = [(r, c) for c, col in enumerate(layout.columns) for r in range(col.rows)] + [
            t.matrix for t in layout.thumbs
        ]
        rows, columns = {r for r, _ in used}, {c for _, c in used}
        if rows != set(range(len(matrix.rows))) or columns != set(range(len(matrix.columns))):
            raise ValueError("matrix の行と列のピンの数が、配列の行と列に一致しません")
        return self


class UniqueKeyLoader(yaml.SafeLoader):
    """同じキーの二重定義を、後勝ちで黙って上書きせずエラーにする。"""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"キー {key!r} が重複しています", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep)


def load(config_dir: Path) -> Design:
    def read(name: str):
        text = (config_dir / f"{name}.yaml").read_text(encoding="utf-8")
        return yaml.load(text, Loader=UniqueKeyLoader)

    return Design(**{name: read(name) for name in Design.model_fields})
