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
# 出典(ZMKのlotus58-layouts.dtsi、左手側)のキー左上座標と大きさ。単位は1/100u。
# T4は回転前の矩形で、回転中心(625, 475)は矩形の中心と一致する。
ZMK_LEFT = {
    **{f"R{r}C{c}": (c * 100, y + r * 100, 100, 100, 0)
       for r in range(4) for c, y in enumerate((50, 37, 12, 0, 12, 25))},
    "ENC": (625, 75, 100, 100, 0),
    "IN": (625, 275, 100, 100, 0),
    "T1": (250, 412, 100, 100, 0),
    "T2": (350, 415, 100, 100, 0),
    "T3": (450, 425, 100, 100, 0),
    "T4": (575, 400, 100, 150, 30),
}  # fmt: skip

# 同じくlotus58.dtsiのmatrix-transform(左手側)
ZMK_LEFT_MATRIX = {
    **{f"R{r}C{c}": (r, c) for r in range(4) for c in range(6)},
    **{"ENC": (4, 0), "T1": (4, 1), "T2": (4, 2), "T3": (4, 3), "T4": (4, 4), "IN": (4, 5)},
}


@pytest.fixture
def layout() -> Layout:
    return load(ROOT / "config").layout


def raw_layout() -> dict:
    return yaml.safe_load((ROOT / "config/layout.yaml").read_text(encoding="utf-8"))


def test_left_matches_zmk_source(layout):
    keys = {k.id.removeprefix("L_"): k for k in build_keys(layout, "left")}
    assert keys.keys() == ZMK_LEFT.keys()
    for name, (x, y, w, h, rot) in ZMK_LEFT.items():
        k = keys[name]
        assert k.x == pytest.approx((x + w / 2) / 100 * layout.pitch_mm), name
        assert k.y == pytest.approx((y + h / 2) / 100 * layout.pitch_mm), name
        assert k.height == pytest.approx(h / 100 * layout.pitch_mm - layout.keycap_gap_mm), name
        assert k.width == pytest.approx(w / 100 * layout.pitch_mm - layout.keycap_gap_mm), name
        assert k.rotation == rot, name
        assert k.matrix == ZMK_LEFT_MATRIX[name], name


def test_right_is_mirror_of_left(layout):
    left, right = build_keys(layout, "left"), build_keys(layout, "right")
    for a, b in zip(left, right, strict=True):
        assert (b.x, b.y, b.rotation, b.matrix) == (-a.x, a.y, -a.rotation, a.matrix)
        mirrored = sorted((-x, y) for x, y in a.corners())
        assert sorted(b.corners()) == [pytest.approx(p) for p in mirrored]


def test_right_legends_read_left_to_right(layout):
    keys = [k for k in build_keys(layout, "right") if k.id.startswith("R_R1")]
    assert [k.legend for k in sorted(keys, key=lambda k: k.x)] == ["Y", "U", "I", "O", "P", "-"]


@pytest.mark.parametrize("side", ["left", "right"])
def test_layout_has_29_keys_and_no_problems(layout, side):
    keys = build_keys(layout, side)
    assert sum(k.kind == "key" for k in keys) == 29
    assert find_problems(keys) == []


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
    enc, inner, *rest = raw["extras"]
    legends = raw["legends"]
    bad_legend = legends["left"] | {"extras": legends["left"]["extras"] | {"T4": "変換"}}
    for change in (
        {"pitch_mm": math.nan},
        {"unknown": 1},
        {"rows": 3},
        {"columns": raw["columns"][1::-1] + raw["columns"][2:]},
        {"extras": [enc | {"w_u": 1.5}, inner, *rest]},
        {"extras": [enc, inner | {"w_u": 0.05}, *rest]},
        {"extras": [enc, inner | {"h_u": True}, *rest]},
        {"extras": [enc, inner | {"id": "A&B"}, *rest]},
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
    for side, part in zip(SIDES, (drawn[:29], drawn[29:]), strict=True):
        keys = [k for k in halves[side] if k.kind == "key"]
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
            keys = [k for k in halves[side] if k.kind == "key"]
            # スイッチの四角の角から中心と角度を求める。pdfplumberのyは下向き
            drawn = []
            # 灰色で描いた図形がスイッチ。回転したT4だけがcurveとして読まれ、描画順でも最後になる
            for shape in [s for s in page.rects + page.curves if s["stroking_color"] == 0.75]:
                pts = [(x * mm, y * mm) for x, y in shape["pts"][:4]]
                (x0, y0), (x1, y1) = pts[0], pts[1]
                assert math.dist(pts[0], pts[1]) == pytest.approx(14, abs=0.01)
                drawn.append(
                    (sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4,
                     math.degrees(math.atan2(y1 - y0, x1 - x0)))
                )  # fmt: skip
            assert_same_geometry(drawn, keys)


def test_cli_generates_reproducible_files(tmp_path, capsys):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    assert main(["--root", str(tmp_path), "generate", "layout"]) == 0
    out = tmp_path / "output/layout"
    first = {p.name: p.read_bytes() for p in out.iterdir()}
    assert first.keys() == {"overview.svg", "print_1to1_a4.pdf"}
    assert main(["--root", str(tmp_path), "generate", "layout"]) == 0
    assert first == {p.name: p.read_bytes() for p in out.iterdir()}
    svg = first["overview.svg"].decode()
    assert len(re.findall(r'<rect class="cap', svg)) == 58
    assert len(re.findall(r'<circle class="cap enc', svg)) == 2


def test_cli_fails_on_interference_and_unimplemented(tmp_path, capsys):
    raw = raw_layout()
    raw["extras"][1]["x_u"] = 6.0
    shutil.copytree(ROOT / "config", tmp_path / "config")
    (tmp_path / "config/layout.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert main(["--root", str(tmp_path), "validate"]) == 1
    assert "干渉: L_" in capsys.readouterr().err
    assert main(["generate", "pcb"]) == 2
    assert "未実装" in capsys.readouterr().err
