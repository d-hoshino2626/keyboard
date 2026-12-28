"""ソケットへの差し込みと導通を確かめる、4キー分の試作基板を作る。

座標は配列データと同じ(mm、xは右、yは手前が正)で、KiCadの基板座標と向きが一致する。
ソケットとダイオードは下面に置く。下の寸法はすべて上面(キーキャップ側)から見た向き。
"""

import json
import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .layout import Key, Point
from .schema import Design

NAME = "trial_4keys"
KEYS = ("R1C3", "R1C4", "R2C3", "R2C4")  # 左手側。傾きの違う2段と、ずれのある2列

# Hadesの端子とソケット(Kailh CPG135001S30)。marbastlibのChoc V2用データによる
CENTER_HOLE = 5.0
PIN_HOLE = 3.0
PIN_COLUMN: Point = (-5.0, 3.75)
PIN_DIODE: Point = (0.0, 5.95)
PAD_COLUMN: Point = (-8.245, 3.75)
PAD_DIODE: Point = (3.245, 5.95)
SOCKET_PAD = (2.65, 2.6)
# ダイオード(1N4148W、SOD-123)。電流は右(アノード)から左(カソード)へ流れる。
# パッドの寸法はKiCad 9標準ライブラリの Diode_SMD:D_SOD-123 と同じ
DIODE: Point = (0.0, -5.0)
DIODE_PAD_X = 1.65
DIODE_PAD = (0.9, 1.2)
CATHODE: Point = (DIODE[0] - DIODE_PAD_X, DIODE[1])
ANODE: Point = (DIODE[0] + DIODE_PAD_X, DIODE[1])

BOARD = (40.0, -34.0, 94.0, 21.0)  # 左、奥、右、手前
CORNER = 2.0
SCREWS = ((43.0, -31.0), (91.0, -31.0), (43.0, 18.0), (91.0, 18.0))
SCREW_HOLE = 2.2  # M2
HEADER = (50.0, 17.0)  # 1番ピン。下面から差す
HEADER_PITCH = 2.54  # 右へ並ぶ
NOTCH = (47.5, 14.5, 60.5, 21.0)  # ピンヘッダーを避けるプレートの切り欠き
TRACK = 0.3


@dataclass(frozen=True)
class Place:
    """キーの位置と傾き。キーを基準にした座標を基板の座標に直す。"""

    x: float
    y: float
    rotation: float

    def __call__(self, point: Point) -> Point:
        c, s = math.cos(math.radians(self.rotation)), math.sin(math.radians(self.rotation))
        px, py = point
        return self.x + px * c - py * s, self.y + px * s + py * c


def trial_keys(left: list[Key]) -> list[Key]:
    by_id = {k.id: k for k in left}
    missing = [name for name in KEYS if f"L_{name}" not in by_id]
    if missing:
        raise ValueError(f"試作基板に使うキーが配列にありません: {', '.join(missing)}")
    return [by_id[f"L_{name}"] for name in KEYS]


def header_x(index: int) -> float:
    return HEADER[0] + index * HEADER_PITCH


def header_pins(design: Design, keys: list[Key]) -> list[str]:
    """ピンヘッダーの並び。左から行2本、列2本。マイコンの端子名を返す。"""
    m = design.electronics.matrix
    rows, columns = sorted({k.matrix[0] for k in keys}), sorted({k.matrix[1] for k in keys})
    return [m.rows[r] for r in rows] + [m.columns[c] for c in columns]


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _n(value: float) -> str:
    return f"{round(value, 4) + 0:g}" if abs(value) < 1e4 else str(value)


def _xy(point: Point) -> str:
    return f"{_n(point[0])} {_n(point[1])}"


def board_text(design: Design, left: list[Key]) -> str:
    if design.electronics.matrix.diode_direction != "col2row":
        raise ValueError("試作基板は diode_direction: col2row だけに対応しています")
    keys = trial_keys(left)
    e, r, d, f = keys
    places = {k.id: Place(k.x, k.y, k.rotation) for k in keys}
    pins = header_pins(design, keys)
    row_net = {k.matrix[0]: design.electronics.matrix.rows[k.matrix[0]] for k in keys}
    col_net = {k.matrix[1]: design.electronics.matrix.columns[k.matrix[1]] for k in keys}
    nets = ["", *pins, *(f"SW_{k.id}" for k in keys)]

    def net(name: str) -> str:
        return f"(net {nets.index(name)} {_q(name)})"

    def text(kind: str, content: str, at: Point, layer: str, size: float = 1.2, angle=0.0) -> str:
        mirror = " (justify mirror)" if layer.startswith("B.") else ""
        return (
            f"({kind} {_q(content)} (at {_xy(at)} {_n(angle)}) (layer {_q(layer)})"
            f" (effects (font (size {size} {size}) (thickness 0.15)){mirror}))"
        )

    def prop(name: str, value: str, layer: str, *, hide: bool, at: Point = (0, 0)) -> str:
        mirror = " (justify mirror)" if layer.startswith("B.") else ""
        return (
            f"(property {_q(name)} {_q(value)} (at {_xy(at)} 0) (layer {_q(layer)})"
            f"{' (hide yes)' if hide else ''}"
            f" (effects (font (size 1 1) (thickness 0.15)){mirror}))"
        )

    def hole(at: Point, drill: float) -> str:
        return (
            f'(pad "" np_thru_hole circle (at {_xy(at)}) (size {drill} {drill}) (drill {drill})'
            ' (layers "F&B.Cu" "*.Mask"))'
        )

    def smd(number: str, at: Point, size: tuple[float, float], angle: float, name: str) -> str:
        return (
            f'(pad "{number}" smd roundrect (at {_xy(at)} {_n(angle)}) (size {size[0]} {size[1]})'
            f' (layers "B.Cu" "B.Mask" "B.Paste") (roundrect_rratio 0.1) {net(name)})'
        )

    def line(kind: str, a: Point, b: Point, layer: str, width: float) -> str:
        stroke = f"(stroke (width {width}) (type solid))"
        return f"({kind} (start {_xy(a)}) (end {_xy(b)}) {stroke} (layer {_q(layer)}))"

    items = []
    for i, k in enumerate(keys, 1):
        angle = -k.rotation  # KiCadの角度は反時計回りが正
        col, sw = col_net[k.matrix[1]], f"SW_{k.id}"
        # 下面から見えるソケットの輪郭(実装位置の目安)
        outline = [(-7.3, 1.45), (2.3, 1.45), (2.3, 8.3), (-7.3, 8.3)]
        body = [
            line("fp_line", a, b, "B.Fab", 0.1)
            for a, b in zip(outline, outline[1:] + outline[:1], strict=True)
        ]
        half = 7.0
        square = [(-half, -half), (half, -half), (half, half), (-half, half)]
        body += [
            line("fp_line", a, b, "F.Fab", 0.1)
            for a, b in zip(square, square[1:] + square[:1], strict=True)
        ]
        items.append(
            "\n    ".join(
                [
                    f'(footprint "Hades_Socket" (layer "B.Cu") (at {_xy((k.x, k.y))} {_n(angle)})',
                    prop("Reference", f"SW{i}", "B.Fab", hide=False),
                    prop("Value", f"CPG135001S30 {k.legend}", "B.Fab", hide=True),
                    "(attr smd)",
                    *body,
                    hole((0, 0), CENTER_HOLE),
                    hole(PIN_COLUMN, PIN_HOLE),
                    hole(PIN_DIODE, PIN_HOLE),
                    smd("1", PAD_COLUMN, SOCKET_PAD, angle, col),
                    smd("2", PAD_DIODE, SOCKET_PAD, angle, sw),
                ]
            )
            + ")"
        )
        # ダイオードの中心を原点にした部品。帯(カソード)の側に線を引く
        center = places[k.id](DIODE)
        items.append(
            "\n    ".join(
                [
                    f'(footprint "D_SOD-123" (layer "B.Cu") (at {_xy(center)} {_n(angle)})',
                    prop("Reference", f"D{i}", "B.SilkS", hide=True),
                    prop("Value", "1N4148W", "B.Fab", hide=True),
                    "(attr smd)",
                    line("fp_line", (-2.5, -1.0), (-2.5, 1.0), "B.SilkS", 0.25),
                    line("fp_line", (-2.5, -1.0), (1.65, -1.0), "B.SilkS", 0.12),
                    line("fp_line", (-2.5, 1.0), (1.65, 1.0), "B.SilkS", 0.12),
                    smd("1", (-DIODE_PAD_X, 0), DIODE_PAD, angle, row_net[k.matrix[0]]),
                    smd("2", (DIODE_PAD_X, 0), DIODE_PAD, angle, sw),
                ]
            )
            + ")"
        )
        items.append(text("gr_text", k.legend, places[k.id]((5.6, -5.8)), "B.SilkS", 1.5, angle))

    header = [
        f'(footprint "PinHeader_1x04" (layer "B.Cu") (at {_xy(HEADER)})',
        prop("Reference", "J1", "B.SilkS", hide=True),
        prop("Value", " ".join(pins), "B.Fab", hide=True),
        "(attr through_hole)",
    ]
    for i, pin in enumerate(pins):
        header.append(
            f'(pad "{i + 1}" thru_hole circle (at {_n(i * HEADER_PITCH)} 0)'
            f' (size 1.7 1.7) (drill 1) (layers "*.Cu" "*.Mask") {net(pin)})'
        )
        at = (header_x(i), HEADER[1] + 2.2)
        items += [text("gr_text", pin, at, side, 1.0) for side in ("F.SilkS", "B.SilkS")]
    items.append("\n    ".join(header) + ")")
    for i, at in enumerate(SCREWS, 1):
        items.append(
            f'(footprint "Hole_M2" (layer "F.Cu") (at {_xy(at)})\n    '
            + prop("Reference", f"H{i}", "F.Fab", hide=True)
            + "\n    "
            + prop("Value", "M2", "F.Fab", hide=True)
            + "\n    (attr exclude_from_pos_files exclude_from_bom)\n    "
            + hole((0, 0), SCREW_HOLE)
            + ")"
        )

    def track(name: str, layer: str, *points: Point) -> None:
        for a, b in zip(points, points[1:], strict=False):
            items.append(
                f"(segment (start {_xy(a)}) (end {_xy(b)}) (width {TRACK}) (layer {_q(layer)})"
                f" (net {nets.index(name)}))"
            )

    def via(name: str, at: Point) -> None:
        items.append(
            f'(via (at {_xy(at)}) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu")'
            f" (net {nets.index(name)}))"
        )

    below_pad: Point = (PAD_COLUMN[0], 6.2)
    above_cathode: Point = (CATHODE[0], -7.2)
    for k in keys:
        at = places[k.id]
        # スイッチからダイオードへ。軸の穴の右側を回る
        path = [PAD_DIODE, (5.5, 3.7), (5.5, -3.0), (3.5, -5.0), ANODE]
        track(f"SW_{k.id}", "B.Cu", *map(at, path))
        track(row_net[k.matrix[0]], "B.Cu", at(CATHODE), at(above_cathode))
        track(col_net[k.matrix[1]], "B.Cu", at(PAD_COLUMN), at(below_pad))
        via(col_net[k.matrix[1]], at(below_pad))
    hy = HEADER[1]
    # 行は下面、列は上面を通す
    for (a, b), x, turn, pin in (((e, r), 46.0, hy, 0), ((d, f), 47.5, 14.5, 1)):
        start = places[a.id](above_cathode)
        name, px = pins[pin], header_x(pin)
        track(name, "B.Cu", start, places[b.id](above_cathode))
        ends = [(px, turn), (px, hy)] if turn != hy else [(px, hy)]
        track(name, "B.Cu", start, (x, start[1]), (x, turn), *ends)
    for (a, b), pin in (((e, d), 2), ((r, f), 3)):
        lower = places[b.id](below_pad)
        name, px = pins[pin], header_x(pin)
        track(name, "F.Cu", places[a.id](below_pad), lower)
        drop = abs(px - lower[0]) if pin == 2 else 2.5
        middle = [(px, lower[1] + drop)] if pin == 2 else [
            (lower[0], lower[1] + drop),
            (px, lower[1] + drop),
        ]  # fmt: skip
        track(name, "F.Cu", lower, *middle, (px, hy))

    x0, y0, x1, y1 = BOARD
    c, k45 = CORNER, CORNER * (1 - math.sqrt(0.5))
    edges = [
        ((x0 + c, y0), (x1 - c, y0)),
        ((x1, y0 + c), (x1, y1 - c)),
        ((x1 - c, y1), (x0 + c, y1)),
        ((x0, y1 - c), (x0, y0 + c)),
    ]
    items += [line("gr_line", a, b, "Edge.Cuts", 0.1) for a, b in edges]
    for (sx, sy), (mx, my), (ex, ey) in (
        ((x0, y0 + c), (x0 + k45, y0 + k45), (x0 + c, y0)),
        ((x1 - c, y0), (x1 - k45, y0 + k45), (x1, y0 + c)),
        ((x1, y1 - c), (x1 - k45, y1 - k45), (x1 - c, y1)),
        ((x0 + c, y1), (x0 + k45, y1 - k45), (x0, y1 - c)),
    ):
        items.append(
            f"(gr_arc (start {_xy((sx, sy))}) (mid {_xy((mx, my))}) (end {_xy((ex, ey))})"
            ' (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'
        )
    items.append(text("gr_text", f"{design.keyboard.name} trial", (74, 18.6), "B.SilkS", 1.2))

    layers = """(layers
    (0 "F.Cu" signal) (2 "B.Cu" signal) (13 "F.Paste" user) (15 "B.Paste" user)
    (5 "F.SilkS" user) (7 "B.SilkS" user) (1 "F.Mask" user) (3 "B.Mask" user)
    (25 "Edge.Cuts" user) (27 "Margin" user) (31 "F.CrtYd" user) (29 "B.CrtYd" user)
    (35 "F.Fab" user) (33 "B.Fab" user))"""
    return "\n  ".join(
        [
            '(kicad_pcb (version 20241229) (generator "keyboard_design") (generator_version "9.0")',
            f'(general (thickness {design.pcb.thickness_mm})) (paper "A4")',
            layers,
            "(setup (pad_to_mask_clearance 0))",
            *(f"(net {i} {_q(n)})" for i, n in enumerate(nets)),
            *items,
        ]
    ) + "\n)\n"  # fmt: skip


def project_text() -> str:
    """設計ルール。一般的な2層基板の製造条件より余裕をとる。"""
    rules = {
        "min_clearance": 0.2,
        "min_track_width": 0.2,
        "min_copper_edge_clearance": 0.5,
        "min_hole_clearance": 0.25,
        "min_hole_to_hole": 0.5,
        "min_through_hole_diameter": 0.3,
        "min_via_annular_width": 0.15,
        "min_via_diameter": 0.6,
    }
    # 部品はこのプログラムが直接描くので、KiCadのライブラリとの比較だけを省く
    severities = {"lib_footprint_issues": "ignore", "lib_footprint_mismatch": "ignore"}
    settings = {"rules": rules, "rule_severities": severities}
    netclass = {"name": "Default", "clearance": 0.2, "track_width": TRACK}
    netclass |= {"via_diameter": 0.8, "via_drill": 0.4, "priority": 2147483647}
    project = {
        "board": {"design_settings": settings},
        "meta": {"filename": f"{NAME}.kicad_pro", "version": 3},
        "net_settings": {"classes": [netclass], "meta": {"version": 4}},
    }
    return json.dumps(project, indent=2) + "\n"


def trial_plate(design: Design, left: list[Key], hole_size: tuple[float, float]):
    """試作基板に重ねるプレート。14mm角の穴、ネジ穴、ピンヘッダーを避ける切り欠き。"""
    from build123d import Axis, Box, Cylinder, Pos, Rot, fillet

    depth = design.pcb.plate_to_pcb_mm
    x0, y0, x1, y1 = BOARD
    plate = Pos((x0 + x1) / 2, -(y0 + y1) / 2, depth / 2) * Box(x1 - x0, y1 - y0, depth)
    plate = fillet(plate.edges().filter_by(Axis.Z), CORNER)
    cuts = [
        Pos(k.x, -k.y, depth / 2) * Rot(0, 0, -k.rotation) * Box(*hole_size, depth)
        for k in trial_keys(left)
    ]
    cuts += [Pos(x, -y, depth / 2) * Cylinder(SCREW_HOLE / 2, depth) for x, y in SCREWS]
    nx0, ny0, nx1, ny1 = NOTCH
    cuts.append(
        Pos((nx0 + nx1) / 2, -(ny0 + ny1) / 2, depth / 2) * Box(nx1 - nx0, ny1 - ny0, depth)
    )
    solids = (plate - cuts).solids()
    if len(solids) != 1 or not solids[0].is_valid:
        raise ValueError("試作用プレートを1つの正しい立体にできませんでした")
    openings = solids[0].faces().sort_by(Axis.Z)[-1].inner_wires()
    if len(openings) != len(KEYS) + len(SCREWS):
        raise ValueError("試作用プレートの穴が、外周か隣の穴とつながっています")
    return solids[0]


def _kicad(*args: str) -> subprocess.CompletedProcess:
    cli = os.environ.get("KICAD_CLI", "kicad-cli")
    if shutil.which(cli) is None:
        raise ValueError(
            "kicad-cli がありません。KiCad 9を入れるか KICAD_CLI で場所を指定してください"
        )
    return subprocess.run([cli, *args], capture_output=True, text=True)


def remove_production_data(out: Path) -> None:
    """古い設計の製造データを、新しい設計の隣に残さない。"""
    shutil.rmtree(out / "gerber", ignore_errors=True)
    for name in (f"{NAME}_gerber.zip", f"{NAME}_board.step", "drc.json"):
        (out / name).unlink(missing_ok=True)


def check_and_export(board: Path) -> list[Path]:
    """設計ルール検査に通ったときだけ、製造用のデータと基板の3Dモデルを書き出す。"""
    out = board.parent / "gerber"
    archive = board.parent / f"{NAME}_gerber.zip"
    model = board.parent / f"{NAME}_board.step"
    report = board.parent / "drc.json"
    remove_production_data(board.parent)
    result = _kicad(
        "pcb", "drc", "--format", "json", "--severity-all", "-o", str(report), str(board)
    )
    if result.returncode or not report.is_file():
        raise ValueError(f"DRCを実行できませんでした:\n{result.stderr}")
    data = json.loads(report.read_text(encoding="utf-8"))
    problems = data["violations"] + data["unconnected_items"]
    if problems:
        lines = [
            f"{p['type']}: {p['description']} {[i['pos'] for i in p['items']]}" for p in problems
        ]
        raise ValueError("DRCで問題が見つかりました:\n" + "\n".join(lines))
    out.mkdir()
    layers = "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts"
    for args in (
        ("pcb", "export", "gerbers", "--layers", layers, "-o", f"{out}/", str(board)),
        ("pcb", "export", "drill", "--excellon-separate-th", "-o", f"{out}/", str(board)),
        ("pcb", "export", "step", "--board-only", "-o", str(model), str(board)),
    ):
        result = _kicad(*args)
        if result.returncode:
            raise ValueError(f"製造データを書き出せませんでした:\n{result.stderr}")
    if not model.is_file():
        raise ValueError("基板の3Dモデルを書き出せませんでした")
    shutil.make_archive(str(archive.with_suffix("")), "zip", out)
    return [report, archive, model]
