import math
import shutil
from pathlib import Path

import pytest
import yaml
from build123d import (
    Axis,
    Box,
    CenterOf,
    GeomType,
    Plane,
    Pos,
    Rot,
    export_step,
    import_step,
    section,
)

from keyboard_design.cli import _write_all, main
from keyboard_design.layout import bounds, build_keys, hole_keys
from keyboard_design.plate import build_plate, load_switch_hole, step_bytes
from keyboard_design.schema import SIDES, load

ROOT = Path(__file__).parents[1]


def copy_inputs(dest):
    shutil.copytree(ROOT / "config", dest / "config")
    shutil.copytree(ROOT / "mechanical", dest / "mechanical")


@pytest.fixture(scope="module")
def design():
    return load(ROOT / "config")


@pytest.fixture(scope="module")
def hole(design):
    return load_switch_hole(design.plate, ROOT)


def boxes(shape, z):
    """高さzの断面にある面ごとの [xmin, xmax, ymin, ymax]。"""
    found = [f.bounding_box() for f in section(shape, section_by=Plane.XY.offset(z)).faces()]
    return sorted([b.min.X, b.max.X, b.min.Y, b.max.Y] for b in found)


def test_switch_hole_matches_user_model(hole):
    """上が14mm角のポケット、下が中央の丸穴と、手前側の端子用の穴。"""
    for z in (3.401, 5.999):  # 段差は下面から3.4mm
        (upper,) = boxes(hole.void, z)
        assert upper == pytest.approx([-7, 7, -7, 7], abs=0.001)
    for z in (0.001, 3.399):
        terminal, pin = boxes(hole.void, z)
        assert terminal == pytest.approx([-7, 1.3, -7, -1.7], abs=0.001)  # yが負 = 手前
        assert pin == pytest.approx([-2.45, 2.45, -2.45, 2.45], abs=0.001)
    # 端子用の穴の角は、中央を中心とする半径4mmの円弧で欠けている
    rounds = [f for f in hole.void.faces() if f.geom_type == GeomType.CYLINDER]
    assert sorted(f.radius for f in rounds) == pytest.approx([2.45, 4], abs=0.001)
    for f in rounds:
        axis = f.axis_of_rotation.position
        assert (axis.X, axis.Y) == pytest.approx((0, 0), abs=0.001)


def test_hole_must_go_through_the_block(design, tmp_path):
    block = Box(16, 16, 6) - Pos(0, 0, 2) * Box(14, 14, 2)  # 上面から2mmのポケットだけ
    file = design.plate.switch_hole.model_copy(
        update={"file": "pocket.step", "rotation_deg": (0, 0, 0)}
    )
    export_step(block, tmp_path / "pocket.step")
    with pytest.raises(ValueError, match="貫通していません"):
        load_switch_hole(design.plate.model_copy(update={"switch_hole": file}), tmp_path)


@pytest.mark.parametrize("side", SIDES)
def test_step_matches_layout(design, hole, side, tmp_path):
    """書き出したSTEPを読み直し、寸法と、全部の穴の形・位置・向きを照合する。"""
    plate, keys = design.plate, build_keys(design.layout, side)
    path = tmp_path / "plate.step"
    path.write_bytes(step_bytes(build_plate(plate, hole, keys), "plate"))
    solids = import_step(path).solids()
    assert len(solids) == 1 and solids[0].is_valid

    squares = hole_keys(keys, hole.width, hole.height)
    x0, y0, x1, y1 = bounds(squares)
    m = plate.margin_mm
    box = solids[0].bounding_box()
    assert (box.min.X, box.max.X) == pytest.approx((x0 - m, x1 + m), abs=0.01)
    assert (box.min.Y, box.max.Y) == pytest.approx((-y1 - m, -y0 + m), abs=0.01)
    assert (box.min.Z, box.max.Z) == pytest.approx((0, plate.thickness_mm), abs=0.001)

    top = solids[0].faces().sort_by(Axis.Z)[-1]
    bottom = solids[0].faces().sort_by(Axis.Z)[0]
    assert len(top.inner_wires()) == len(keys)
    assert len(bottom.inner_wires()) == 2 * len(keys)
    centers = [w.center(CenterOf.BOUNDING_BOX) for w in top.inner_wires()]
    pins = [f for f in solids[0].faces() if f.geom_type == GeomType.CYLINDER and f.radius < 2.5]
    assert len(pins) == len(keys)
    for k in keys:
        assert min(math.dist((c.X, c.Y), (k.x, -k.y)) for c in centers) < 0.01, k.id
        # 端子用の穴の隅は、キーから見て左手前(x=-7, y=-7)と右手前(x=1.3, y=-7)にある
        place = Pos(k.x, -k.y) * Rot(0, 0, -k.rotation)
        for corner in ((-7, -7), (1.3, -7)):
            p = (place * Pos(*corner)).position
            assert min(abs(v.X - p.X) + abs(v.Y - p.Y) for v in bottom.vertices()) < 0.01, k.id


def convex_hull(points):
    """実装とは別の方法(Andrewのアルゴリズム)で凸包を求める。"""

    def half(pts):
        chain = []
        for x, y in pts:
            while len(chain) > 1:
                (x1, y1), (x2, y2) = chain[-2:]
                if (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) > 0:
                    break
                chain.pop()
            chain.append((x, y))
        return chain[:-1]

    pts = sorted(points)
    return half(pts) + half(pts[::-1])


@pytest.mark.parametrize("side", SIDES)
def test_volume_is_rounded_hull_minus_holes(design, hole, side):
    plate, keys = design.plate, build_keys(design.layout, side)
    hull = convex_hull([p for k in hole_keys(keys, hole.width, hole.height) for p in k.corners()])
    edges = list(zip(hull, hull[1:] + hull[:1], strict=True))
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in edges) / 2
    perimeter = sum(math.dist(a, b) for a, b in edges)
    m = plate.margin_mm
    outline = area + perimeter * m + math.pi * m**2  # 凸形状を角丸でmだけ広げた面積
    expected = outline * plate.thickness_mm - len(keys) * hole.void.volume
    assert build_plate(plate, hole, keys).volume == pytest.approx(expected, rel=1e-6)


def test_failed_write_restores_previous_files(tmp_path):
    (tmp_path / "a").write_bytes(b"old")
    (tmp_path / "c").mkdir()  # ファイルで置き換えられないので失敗する
    with pytest.raises(OSError):
        _write_all(tmp_path, {"a": b"new", "b": b"new", "c": b"new"})
    assert (tmp_path / "a").read_bytes() == b"old"
    assert {p.name for p in tmp_path.iterdir()} == {"a", "c"}


def test_switch_center_is_top_opening(design, tmp_path):
    """端子用の逃げが手前に1mm張り出しても、上のポケットの中心がキーの中心になる。"""
    block = Box(17, 17, 6) - Pos(0, 0, 1.7) * Box(14, 14, 2.6) - Pos(0, -5, -1.3) * Box(8, 6, 3.4)
    file = design.plate.switch_hole.model_copy(
        update={"file": "offset.step", "rotation_deg": (0, 0, 0)}
    )
    export_step(block, tmp_path / "offset.step")
    hole = load_switch_hole(design.plate.model_copy(update={"switch_hole": file}), tmp_path)
    assert boxes(hole.void, 5)[0] == pytest.approx([-7, 7, -7, 7], abs=0.001)
    assert (hole.width, hole.height) == pytest.approx((14, 16), abs=0.001)
    assert hole.opening == pytest.approx((14, 14), abs=0.001)


def test_plate_values_requested_by_user(design):
    assert (design.plate.thickness_mm, design.plate.margin_mm) == (6, 5)


def test_connected_holes_are_rejected(design):
    keys = build_keys(design.layout, "left")
    # 20度の段で隣り合う穴がちょうど接する大きさ
    touching = (keys[1].x - keys[0].x) * math.cos(math.radians(keys[0].rotation))
    hole_keys(keys, touching - 0.01, touching - 0.01)
    for size in (touching, touching + 0.1):
        with pytest.raises(ValueError, match="穴がつながります"):
            hole_keys(keys, size, size)


def test_upside_down_hole_is_rejected(design):
    file = design.plate.switch_hole.model_copy(update={"rotation_deg": (-90, 0, 0)})
    with pytest.raises(ValueError, match="上下が逆"):
        load_switch_hole(design.plate.model_copy(update={"switch_hole": file}), ROOT)


def test_validate_checks_holes_between_keys(tmp_path, capsys):
    copy_inputs(tmp_path)
    path = tmp_path / "config/layout.yaml"
    text = path.read_text(encoding="utf-8").replace("pitch_mm: 19.05", "pitch_mm: 14.0")
    path.write_text(text, encoding="utf-8")
    assert main(["--root", str(tmp_path), "validate"]) == 1
    assert "穴がつながります" in capsys.readouterr().err


def test_validate_checks_switch_hole(tmp_path, capsys):
    copy_inputs(tmp_path)
    assert main(["--root", str(tmp_path), "validate"]) == 0
    path = tmp_path / "config/plate.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    for thickness in (2.0, 6.0005):
        path.write_text(yaml.safe_dump(raw | {"thickness_mm": thickness}), encoding="utf-8")
        assert main(["--root", str(tmp_path), "validate"]) == 1
        assert "厚み" in capsys.readouterr().err
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    (tmp_path / "mechanical/switch_hole/hades.step").unlink()
    assert main(["--root", str(tmp_path), "validate"]) == 1
    assert "STEPがありません" in capsys.readouterr().err


def test_cli_generates_reproducible_step(tmp_path):
    copy_inputs(tmp_path)
    out = tmp_path / "output/mechanical"
    runs = []
    for _ in range(2):
        assert main(["--root", str(tmp_path), "generate", "mechanical"]) == 0
        runs.append({p.name: p.read_bytes() for p in out.iterdir()})
    assert runs[0].keys() == {"plate_left.step", "plate_right.step"}
    assert runs[0] == runs[1]
