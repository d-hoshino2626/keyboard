import math
import re
import shutil
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

import pdfplumber
import pytest
import yaml
from pydantic import ValidationError

from keyboard_design.cli import main
from keyboard_design.drawing import overview_svg, print_pdf
from keyboard_design.layout import build_keys, find_problems, overlap
from keyboard_design.schema import SIDES, Keyboard, Layout, load

ROOT = Path(__file__).parents[1]
# 実機SparAkasha(MIT、te9no/zmk-config-SparAkashaAnanta fb5f6e8)のSAA.dtsiから求めた、
# 左手側の小指外側列のキー中心(u)と角度。Q段、A段、Z段の順
SPAR_AKASHA = [(1.84, -1.22, 15), (1.66, -0.15, 5), (1.66, 0.93, -5)]


@pytest.fixture
def layout() -> Layout:
    return load(ROOT / "config").layout


def raw_layout() -> dict:
    return yaml.safe_load((ROOT / "config/layout.yaml").read_text(encoding="utf-8"))


def by_name(layout, side="left"):
    return {k.id[2:]: k for k in build_keys(layout, side)}


def test_arc_matches_real_lotus_keyboard(layout):
    """実機の座標をA段が水平になるように5度戻し、円弧の形と角度を比べる。"""
    keys = by_name(layout)
    home, (hx, hy, home_angle) = keys["R2C0"], SPAR_AKASHA[1]
    c, s = math.cos(math.radians(home_angle)), math.sin(math.radians(home_angle))
    for name, (x, y, angle) in zip(("R1C0", "R2C0", "R3C0"), SPAR_AKASHA, strict=True):
        dx, dy = x - hx, y - hy
        expected = (dx * c + dy * s, dy * c - dx * s)
        k = keys[name]
        actual = ((k.x - home.x) / layout.pitch_mm, (k.y - home.y) / layout.pitch_mm)
        assert actual == pytest.approx(expected, abs=0.02), name
        assert k.rotation == angle - home_angle, name


def test_columns_curve_inward(layout):
    keys = by_name(layout)
    for c in range(6):
        assert keys[f"R0C{c}"].x > keys[f"R1C{c}"].x > keys[f"R2C{c}"].x
        assert keys[f"R3C{c}"].x > keys[f"R2C{c}"].x


def test_adjacent_cells_touch_at_inner_corner(layout):
    cells = Layout.model_validate(raw_layout() | {"keycap_gap_mm": 0})
    keys = by_name(cells)
    for r in range(3):
        _, _, lower_right, _ = keys[f"R{r}C0"].corners()
        _, upper_right, _, _ = keys[f"R{r + 1}C0"].corners()
        assert lower_right == pytest.approx(upper_right)


def test_right_is_mirror_of_left(layout):
    left, right = build_keys(layout, "left"), build_keys(layout, "right")
    for a, b in zip(left, right, strict=True):
        assert (b.x, b.y, b.rotation, b.matrix) == (-a.x, a.y, -a.rotation, a.matrix)
        mirrored = sorted((-x, y) for x, y in a.corners())
        assert sorted(b.corners()) == [pytest.approx(p) for p in mirrored]


def test_right_legends_read_left_to_right(layout):
    keys = [k for k in build_keys(layout, "right") if k.id.startswith("R_R1")]
    assert [k.legend for k in sorted(keys, key=lambda k: k.x)] == ["Y", "U", "I", "O", "P", "="]


@pytest.mark.parametrize("side", ["left", "right"])
def test_layout_has_30_keys_and_no_problems(layout, side):
    keys = build_keys(layout, side)
    assert len(keys) == 30
    assert find_problems(keys) == []


def test_matrix_fills_5_rows_by_6_columns(layout):
    keys = by_name(layout)
    for name, k in keys.items():
        if name.startswith("R"):
            assert name == f"R{k.matrix[0]}C{k.matrix[1]}"
    assert [keys[t].matrix for t in ("T1", "T2", "T3")] == [(4, 3), (4, 4), (4, 5)]
    assert {k.matrix for k in keys.values()} == {(r, c) for r in range(5) for c in range(6)}


def test_us_ansi_characters_are_all_present(layout):
    legends = {k.legend for side in SIDES for k in build_keys(layout, side)}
    assert set("ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890`-=[]\\;',./") <= legends


def test_overlap_considers_rotation(layout):
    a = replace(build_keys(layout, "left")[0], x=0, y=0, width=10, height=10, rotation=0)
    b = replace(a, x=11)
    assert not overlap(a, b)
    assert not overlap(a, replace(a, x=10))  # 接しているだけ
    assert overlap(a, replace(b, rotation=45))


def test_problems_are_reported(layout):
    keys = build_keys(layout, "left")
    bad = [*keys, replace(keys[0], x=keys[0].x + 1)]
    text = "\n".join(find_problems(bad))
    assert "キーIDが重複" in text and "マトリクス位置が重複" in text and "干渉" in text


def test_schema_rejects_bad_input():
    raw = raw_layout()
    first, *rest = raw["thumbs"]
    legends = raw["legends"]
    bad_legend = legends["left"] | {"thumbs": legends["left"]["thumbs"] | {"T2": "変換"}}
    for change in (
        {"pitch_mm": math.nan},
        {"unknown": 1},
        {"row_angles_deg": [20, 10, 0, -10]},
        {"row_angles_deg": [20, 10, 0, -10, -25]},
        {"row_angles_deg": [-20, -10, 0, 10, 20]},
        {"row_angles_deg": [25, 15, 5, -5, -15]},
        {"row_angles_deg": [15, 10, 5, 0, -5]},
        {"columns": raw["columns"][1::-1] + raw["columns"][2:]},
        {"thumbs": [first | {"x_u": True}, *rest]},
        {"thumbs": [first | {"id": "C0"}, *rest]},
        {"legends": legends | {"left": bad_legend}},
    ):
        with pytest.raises(ValidationError):
            Layout.model_validate(raw | change)


def test_duplicate_yaml_key_is_rejected(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    path = tmp_path / "config/layout.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\npitch_mm: 18\n", encoding="utf-8")
    with pytest.raises(yaml.YAMLError, match="pitch_mm"):
        load(tmp_path / "config")


def test_host_ble_is_required():
    raw = yaml.safe_load((ROOT / "config/keyboard.yaml").read_text(encoding="utf-8"))
    with pytest.raises(ValidationError):
        Keyboard.model_validate(raw | {"host_connections": ["usb"]})


def assert_same_geometry(drawn, keys):
    """図から読んだ (中心x, 中心y, 角度) を、最初のキーを基準にモデルと照合する。"""
    assert len(drawn) == len(keys)
    dx, dy = drawn[0][0] - keys[0].x, drawn[0][1] - keys[0].y
    for (x, y, angle), k in zip(drawn, keys, strict=True):
        assert (x - dx, y - dy) == pytest.approx((k.x, k.y), abs=0.01), k.id
        assert angle == pytest.approx(k.rotation, abs=0.1), k.id


def test_svg_geometry_matches_model():
    design = load(ROOT / "config")
    halves = {s: build_keys(design.layout, s) for s in SIDES}
    root = ElementTree.fromstring(overview_svg(design, halves))
    width = float(root.get("width").removesuffix("mm"))
    assert float(root.get("viewBox").split()[2]) == pytest.approx(width)  # 1単位 = 1mm
    drawn = []
    for e in root.iter("{http://www.w3.org/2000/svg}rect"):
        if "cap" in e.get("class"):
            w, h = float(e.get("width")), float(e.get("height"))
            angle, cx, cy = map(float, re.findall(r"-?[\d.]+", e.get("transform")))
            assert (cx, cy) == pytest.approx(
                (float(e.get("x")) + w / 2, float(e.get("y")) + h / 2), abs=0.01
            )
            drawn.append((cx, cy, angle, w, h))
    for side, part in zip(SIDES, (drawn[:30], drawn[30:]), strict=True):
        keys = halves[side]
        assert_same_geometry([d[:3] for d in part], keys)
        for d, k in zip(part, keys, strict=True):
            assert d[3:] == pytest.approx((k.width, k.height), abs=0.01)


def test_pdf_geometry_is_actual_size():
    design = load(ROOT / "config")
    halves = {s: build_keys(design.layout, s) for s in SIDES}
    mm = 25.4 / 72
    with pdfplumber.open(BytesIO(print_pdf(design, halves))) as pdf:
        assert len(pdf.pages) == 2
        for page, side in zip(pdf.pages, SIDES, strict=True):
            assert (page.width * mm, page.height * mm) == pytest.approx((297, 210), abs=0.1)
            assert max(ln["width"] for ln in page.lines) * mm == pytest.approx(100, abs=0.01)
            keys = halves[side]
            # スイッチの四角の角から中心と角度を求める。pdfplumberのyは下向き
            drawn = []
            # 灰色で描いた図形がスイッチ。回転の有無で種類が分かれるので、近いキーに対応付ける
            for shape in [s for s in page.rects + page.curves if s["stroking_color"] == 0.75]:
                pts = [(x * mm, y * mm) for x, y in shape["pts"][:4]]
                (x0, y0), (x1, y1) = pts[0], pts[1]
                assert math.dist(pts[0], pts[1]) == pytest.approx(14, abs=0.01)
                drawn.append(
                    (sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4,
                     math.degrees(math.atan2(y1 - y0, x1 - x0)))
                )  # fmt: skip
            # 全体の中心どうしを合わせてから、モデルの順に並べ替える
            n = len(keys)
            dx = (sum(d[0] for d in drawn) - sum(k.x for k in keys)) / n
            dy = (sum(d[1] for d in drawn) - sum(k.y for k in keys)) / n
            ordered = [
                min(drawn, key=lambda d: math.dist(d[:2], (k.x + dx, k.y + dy))) for k in keys
            ]
            assert len(drawn) == len(set(ordered))
            assert_same_geometry(ordered, keys)


def test_cli_generates_reproducible_files(tmp_path, capsys):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    assert main(["--root", str(tmp_path), "generate", "layout"]) == 0
    out = tmp_path / "output/layout"
    first = {p.name: p.read_bytes() for p in out.iterdir()}
    assert first.keys() == {"overview.svg", "print_1to1_a4.pdf"}
    assert main(["--root", str(tmp_path), "generate", "layout"]) == 0
    assert first == {p.name: p.read_bytes() for p in out.iterdir()}
    svg = first["overview.svg"].decode()
    assert len(re.findall(r'<rect class="cap', svg)) == 60


def test_cli_fails_on_interference_and_unimplemented(tmp_path, capsys):
    raw = raw_layout()
    raw["thumbs"][1]["x_u"] = 5.0
    shutil.copytree(ROOT / "config", tmp_path / "config")
    (tmp_path / "config/layout.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert main(["--root", str(tmp_path), "validate"]) == 1
    assert "干渉: L_" in capsys.readouterr().err
    assert main(["generate", "pcb"]) == 2
    assert "未実装" in capsys.readouterr().err
