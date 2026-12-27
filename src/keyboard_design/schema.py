"""config/ のYAMLを検証するスキーマ。"""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, Strict, model_validator

Side = Literal["left", "right"]
# 真偽値や文字列を数値に変換しない(YAMLの書き間違いを見逃さないため)
Number = Annotated[float, Strict()]
Integer = Annotated[int, Strict()]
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


class Extra(Model):
    id: str = Field(pattern=r"^[A-Z][A-Z0-9]*$")
    kind: Literal["key", "encoder"] = "key"
    x_u: Number
    y_u: Number
    w_u: Number = Field(default=1, gt=0)
    h_u: Number = Field(default=1, gt=0)
    rotation_deg: Number = 0
    matrix: tuple[Integer, Integer]


class Legends(Model):
    main: list[list[str]]
    extras: dict[str, str]


class Layout(Model):
    pitch_mm: Number = Field(gt=0)
    keycap_gap_mm: Number = Field(ge=0)
    rows: Integer = Field(gt=0)
    columns: list[Column] = Field(min_length=1)
    extras: list[Extra]
    legends: dict[Side, Legends]

    @model_validator(mode="after")
    def check(self) -> "Layout":
        if self.keycap_gap_mm >= self.pitch_mm:
            raise ValueError("keycap_gap_mm は pitch_mm より小さくしてください")
        xs = [c.x_u for c in self.columns]
        if any(a >= b for a, b in zip(xs, xs[1:], strict=False)):
            raise ValueError("columns は x_u の小さい順(外側から内側)に並べてください")
        for e in self.extras:
            if min(e.w_u, e.h_u) * self.pitch_mm <= self.keycap_gap_mm:
                raise ValueError(f"{e.id}: keycap_gap_mm を引くと大きさが0以下になります")
            if e.kind == "encoder" and e.w_u != e.h_u:
                raise ValueError(f"{e.id}: エンコーダーは円なので w_u と h_u を同じにしてください")
        extra_ids = {e.id for e in self.extras}
        for side in SIDES:
            if side not in self.legends:
                raise ValueError(f"legends.{side} がありません")
            legends = self.legends[side]
            shape = [len(row) for row in legends.main]
            if shape != [len(self.columns)] * self.rows:
                raise ValueError(
                    f"legends.{side}.main が {self.rows}行x{len(self.columns)}列でない"
                )
            texts = [t for row in legends.main for t in row] + list(legends.extras.values())
            for text in texts:
                if not (text.isascii() and text.isprintable()):
                    raise ValueError(
                        f"刻印 {text!r}: 印刷用PDFで表示できる英数字と記号だけ使えます"
                    )
            if set(legends.extras) != extra_ids:
                raise ValueError(f"legends.{side}.extras のIDが extras と一致しない")
        return self


class Design(Model):
    keyboard: Keyboard
    layout: Layout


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

    return Design(keyboard=read("keyboard"), layout=read("layout"))
