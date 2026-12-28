import math
import os
import re
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from build123d import Axis, GeomType, Vertex, import_step

from keyboard_design import trial_pcb
from keyboard_design.cli import main
from keyboard_design.layout import build_keys
from keyboard_design.plate import load_switch_hole
from keyboard_design.schema import load

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def design():
    return load(ROOT / "config")


@pytest.fixture(scope="module")
def left(design):
    return build_keys(design.layout, "left")


@pytest.fixture(scope="module")
def board(design, left):
    return trial_pcb.board_text(design, left)


def footprints(board, name):
    """部品ごとの (x, y, 角度, 本文)。"""
    found = []
    for block in re.split(r"\n  \(footprint ", board)[1:]:
        if block.startswith(f'"{name}"'):
            block = block.split("\n  (")[0]
            at = re.search(r"\(at (\S+) (\S+)(?: (\S+))?\)", block).groups(default="0")
            found.append((*map(float, at), block))
    return found


def pad_nets(block):
    """パッド番号ごとの、部品を基準にした位置とネット名。"""
    pattern = r'\(pad "(\d)" smd roundrect \(at (\S+) (\S+) \S+\).*?\(net \d+ "(.*?)"\)'
    return {n: ((float(x), float(y)), net) for n, x, y, net in re.findall(pattern, block)}


def test_keys_are_placed_as_in_layout(board, left):
    sockets = footprints(board, "Hades_Socket")
    keys = trial_pcb.trial_keys(left)
    assert [k.legend for k in keys] == ["E", "R", "D", "F"]
    for (x, y, angle, _), key in zip(sockets, keys, strict=True):
        assert (x, y) == pytest.approx((key.x, key.y), abs=0.001)
        assert angle == -key.rotation  # KiCadは反時計回りが正


def test_nets_follow_firmware_pins(design, board, left):
    """列 -> スイッチ -> ダイオードのアノード、カソード -> 行 の順につながる。"""
    m = design.electronics.matrix
    sockets, diodes = footprints(board, "Hades_Socket"), footprints(board, "D_SOD-123")
    for key, socket, diode in zip(trial_pcb.trial_keys(left), sockets, diodes, strict=True):
        row, col = key.matrix
        switch, d = pad_nets(socket[3]), pad_nets(diode[3])
        assert switch["1"][1] == m.columns[col]
        assert switch["2"][1] == d["2"][1] == f"SW_{key.id}"
        assert d["1"][1] == m.rows[row]
        # 帯(カソード)の太い線は1番パッドの側にある
        band = re.search(r"\(start (\S+) \S+\) \(end \1 \S+\) \(stroke \(width 0.25\)", diode[3])
        assert float(band[1]) < d["1"][0][0] < d["2"][0][0]
    header = re.findall(r'thru_hole circle.*?\(net \d+ "(.*?)"\)', board)
    assert header == ["D7", "D8", "D3", "D4"]


def test_pins_fit_the_tested_switch_hole(design):
    """端子と軸の位置が、実物で確認済みのプレートの下側の穴に入っている。"""
    void = load_switch_hole(design.plate, ROOT).void
    for x, y in ((0, 0), trial_pcb.PIN_COLUMN, trial_pcb.PIN_DIODE):
        assert void.is_inside((x, -y, 1)), (x, y)
    # 左右を取り違えると、列側の端子は穴から外れる
    x, y = trial_pcb.PIN_COLUMN
    assert not void.is_inside((-x, -y, 1))


def test_plate_matches_board(design, left):
    plate = trial_pcb.trial_plate(design, left, (14, 14))
    box = plate.bounding_box()
    x0, y0, x1, y1 = trial_pcb.BOARD
    assert (box.min.X, box.max.X, box.min.Y, box.max.Y) == pytest.approx((x0, x1, -y1, -y0))
    assert box.size.Z == pytest.approx(design.pcb.plate_to_pcb_mm)
    top = plate.faces().sort_by(Axis.Z)[-1]
    assert len(top.inner_wires()) == len(trial_pcb.KEYS) + len(trial_pcb.SCREWS)
    for i in range(4):  # ピンヘッダーのはんだ付け部分に、プレートが重ならない
        x, y = trial_pcb.header_x(i), trial_pcb.HEADER[1]
        assert plate.distance_to(Vertex(x, -y, 0)) > 1.7 / 2 + 1


def test_plate_openings_line_up_with_board(design, board, left):
    """プレートの穴の角とネジ穴を、KiCadの部品の座標と角度から求めた位置と照合する。"""
    plate = trial_pcb.trial_plate(design, left, (14, 14))
    corners = [(v.X, -v.Y) for v in plate.vertices()]
    for x, y, angle, _ in footprints(board, "Hades_Socket"):
        place = trial_pcb.Place(x, y, -angle)
        for corner in ((-7, -7), (7, -7), (7, 7), (-7, 7)):
            assert min(math.dist(place(corner), c) for c in corners) < 0.001
    screws = [f for f in plate.faces() if f.geom_type == GeomType.CYLINDER and f.radius < 1.5]
    centers = [f.axis_of_rotation.position for f in screws]
    holes = footprints(board, "Hole_M2")
    assert len(centers) == len(holes) == 4
    for x, y, _, _ in holes:
        assert min(math.dist((x, -y), (c.X, c.Y)) for c in centers) < 0.001


def test_missing_key_is_reported(design, left):
    with pytest.raises(ValueError, match="R2C4"):
        trial_pcb.board_text(design, [k for k in left if k.id != "L_R2C4"])


def test_plate_hole_reaching_the_edge_is_rejected(design, left):
    moved = [replace(k, x=k.x + 5.5) if k.id == "L_R1C4" else k for k in left]
    with pytest.raises(ValueError, match="つながっています"):
        trial_pcb.trial_plate(design, moved, (14, 14))


def test_same_legend_does_not_join_nets(design, left):
    board = trial_pcb.board_text(design, [replace(k, legend="X") for k in left])
    assert len({pad_nets(f[3])["2"][1] for f in footprints(board, "Hades_Socket")}) == 4


def test_right_side_is_rejected(capsys):
    with pytest.raises(SystemExit):
        main(["build", "pcb", "--side", "right"])
    assert "左手側だけ" in capsys.readouterr().err


@pytest.mark.parametrize("broken", [False, True])
def test_old_production_data_is_removed(tmp_path, broken):
    """作り直したときも、設定の誤りで失敗したときも、古い製造データを残さない。"""
    shutil.copytree(ROOT / "config", tmp_path / "config")
    shutil.copytree(ROOT / "mechanical", tmp_path / "mechanical")
    if broken:
        (tmp_path / "config/pcb.yaml").write_text("thickness_mm: 0\n", encoding="utf-8")
    out = tmp_path / "output/pcb"
    (out / "gerber").mkdir(parents=True)
    old = [out / f"{trial_pcb.NAME}_gerber.zip", out / "drc.json", out / "gerber/old.gbl"]
    old.append(out / f"{trial_pcb.NAME}_board.step")
    for path in old:
        path.write_bytes(b"old")
    assert main(["--root", str(tmp_path), "generate", "pcb"]) == (1 if broken else 0)
    assert not any(p.exists() for p in old)
    assert (out / f"{trial_pcb.NAME}.kicad_pcb").exists() != broken


def test_unsupported_diode_direction_is_rejected(design, left):
    matrix = design.electronics.matrix.model_copy(update={"diode_direction": "row2col"})
    electronics = design.electronics.model_copy(update={"matrix": matrix})
    with pytest.raises(ValueError, match="col2row"):
        trial_pcb.board_text(design.model_copy(update={"electronics": electronics}), left)


def test_missing_kicad_is_reported(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KICAD_CLI", str(tmp_path / "none"))
    shutil.copytree(ROOT / "config", tmp_path / "config")
    shutil.copytree(ROOT / "mechanical", tmp_path / "mechanical")
    assert main(["--root", str(tmp_path), "build", "pcb"]) == 1
    assert "kicad-cli" in capsys.readouterr().err
    assert not list((tmp_path / "output").rglob("*.zip"))


def check_board_model(path, design):
    """基板の3Dモデルの外形と、プレートに重なるスイッチ穴とネジ穴の位置を照合する。"""
    (solid,) = import_step(path).solids()
    box = solid.bounding_box()
    x0, y0, x1, y1 = trial_pcb.BOARD
    assert (box.min.X, box.max.X, box.min.Y, box.max.Y) == pytest.approx(
        (x0, x1, -y1, -y0), abs=0.01
    )
    holes = [
        (f.radius * 2, f.axis_of_rotation.position)
        for f in solid.faces()
        if f.geom_type == GeomType.CYLINDER
    ]
    expected = [(trial_pcb.SCREW_HOLE, p) for p in trial_pcb.SCREWS]
    for key in trial_pcb.trial_keys(build_keys(design.layout, "left")):
        place = trial_pcb.Place(key.x, key.y, key.rotation)
        expected.append((trial_pcb.CENTER_HOLE, (key.x, key.y)))
        pins = (trial_pcb.PIN_COLUMN, trial_pcb.PIN_DIODE)
        expected += [(trial_pcb.PIN_HOLE, place(p)) for p in pins]
    for diameter, (x, y) in expected:
        same = [c for d, c in holes if d == pytest.approx(diameter, abs=0.01)]
        assert min(math.dist((x, -y), (c.X, c.Y)) for c in same) < 0.01


@pytest.mark.skipif(shutil.which(os.environ.get("KICAD_CLI", "kicad-cli")) is None, reason="KiCad")
def test_drc_finds_a_missing_connection():
    """DRCに通ることと、配線を1本消すと検出されること。生成物の隣で試す。"""
    out = ROOT / "output" / "pcb-test"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    try:
        design = load(ROOT / "config")
        text = trial_pcb.board_text(design, build_keys(design.layout, "left"))
        (out / f"{trial_pcb.NAME}.kicad_pro").write_text(trial_pcb.project_text())
        path = out / f"{trial_pcb.NAME}.kicad_pcb"
        path.write_text(text, encoding="utf-8")
        outputs = trial_pcb.check_and_export(path)
        assert all(p.is_file() for p in outputs)
        check_board_model(outputs[-1], design)
        segment = next(ln for ln in text.splitlines() if ln.strip().startswith("(segment"))
        path.write_text(text.replace(segment + "\n", "", 1), encoding="utf-8")
        with pytest.raises(ValueError, match="unconnected"):
            trial_pcb.check_and_export(path)
        assert not list(out.glob("*.zip")) and not list(out.glob("*.step"))
    finally:
        shutil.rmtree(out)


def test_place_rotates_clockwise():
    x, y = trial_pcb.Place(10, 20, 90)((1, 0))
    assert (x, y) == pytest.approx((10, 21)) and math.isfinite(x)
