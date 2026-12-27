import math
import shutil
from pathlib import Path

import pytest
import yaml
from build123d import Axis, CenterOf, GeomType, import_step

from keyboard_design.cli import _write_all, main
from keyboard_design.layout import bounds, build_keys, hole_keys
from keyboard_design.plate import build_plate, step_bytes
from keyboard_design.schema import SIDES, load

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def design():
    return load(ROOT / "config")


@pytest.mark.parametrize("side", SIDES)
def test_step_matches_layout(design, side, tmp_path):
    """書き出したSTEPを読み直し、寸法と穴の位置を配列データと照合する。"""
    keys = build_keys(design.layout, side)
    path = tmp_path / "plate.step"
    path.write_bytes(step_bytes(build_plate(design.plate, keys), "plate"))
    solids = import_step(path).solids()
    assert len(solids) == 1 and solids[0].is_valid

    plate = design.plate
    squares = hole_keys(plate, keys)
    x0, y0, x1, y1 = bounds(squares)
    m = plate.margin_mm
    box = solids[0].bounding_box()
    assert (box.min.X, box.max.X) == pytest.approx((x0 - m, x1 + m), abs=0.01)
    assert (box.min.Y, box.max.Y) == pytest.approx((-y1 - m, -y0 + m), abs=0.01)
    assert (box.min.Z, box.max.Z) == pytest.approx((0, plate.thickness_mm), abs=0.001)

    top = solids[0].faces().sort_by(Axis.Z)[-1]
    holes = {}
    for wire in top.inner_wires():
        c = wire.center(CenterOf.MASS)
        holes[min(squares, key=lambda k: (c.X - k.x) ** 2 + (c.Y + k.y) ** 2)] = wire
    assert len(top.inner_wires()) == len(holes) == len(keys)
    for square, wire in holes.items():
        assert [e.length for e in wire.edges()] == pytest.approx([plate.hole_mm] * 4, abs=0.001)
        for x, y in square.corners():
            assert min(abs(v.X - x) + abs(v.Y + y) for v in wire.vertices()) < 0.01, square.id
    # 外周から最も近い穴の縁までの距離
    outer = top.outer_wire()
    assert min(outer.distance_to(w) for w in holes.values()) == pytest.approx(m, abs=0.01)
    assert all(f.geom_type in (GeomType.PLANE, GeomType.CYLINDER) for f in solids[0].faces())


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
def test_outline_is_rounded_convex_hull(design, side):
    plate, keys = design.plate, build_keys(design.layout, side)
    hull = convex_hull([p for k in hole_keys(plate, keys) for p in k.corners()])
    edges = list(zip(hull, hull[1:] + hull[:1], strict=True))
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in edges) / 2
    perimeter = sum(math.dist(a, b) for a, b in edges)
    m = plate.margin_mm
    outline = area + perimeter * m + math.pi * m**2  # 凸形状を角丸でmだけ広げた面積
    expected = (outline - len(keys) * plate.hole_mm**2) * plate.thickness_mm
    assert build_plate(plate, keys).volume == pytest.approx(expected, rel=1e-6)


def test_failed_write_restores_previous_files(tmp_path):
    (tmp_path / "a").write_bytes(b"old")
    (tmp_path / "c").mkdir()  # ファイルで置き換えられないので失敗する
    with pytest.raises(OSError):
        _write_all(tmp_path, {"a": b"new", "b": b"new", "c": b"new"})
    assert (tmp_path / "a").read_bytes() == b"old"
    assert {p.name for p in tmp_path.iterdir()} == {"a", "c"}


def test_plate_values_requested_by_user(design):
    plate = design.plate
    assert (plate.thickness_mm, plate.hole_mm, plate.margin_mm) == (2, 16.6, 5)


def test_connected_holes_are_rejected(design):
    keys = build_keys(design.layout, "left")
    # 20度の段で隣り合う穴がちょうど接する大きさ
    touching = (keys[1].x - keys[0].x) * math.cos(math.radians(keys[0].rotation))
    for hole, ok in ((touching - 0.01, True), (touching, False), (touching + 0.1, False)):
        plate = design.plate.model_copy(update={"hole_mm": hole})
        if ok:
            hole_keys(plate, keys)
        else:
            with pytest.raises(ValueError, match="穴がつながります"):
                hole_keys(plate, keys)


def test_validate_checks_holes(tmp_path, capsys):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    path = tmp_path / "config/plate.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) | {"hole_mm": 18.7}
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert main(["--root", str(tmp_path), "validate"]) == 1
    assert "穴がつながります" in capsys.readouterr().err


def test_cli_generates_reproducible_step(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    out = tmp_path / "output/mechanical"
    runs = []
    for _ in range(2):
        assert main(["--root", str(tmp_path), "generate", "mechanical"]) == 0
        runs.append({p.name: p.read_bytes() for p in out.iterdir()})
    assert runs[0].keys() == {"plate_left.step", "plate_right.step"}
    assert runs[0] == runs[1]
