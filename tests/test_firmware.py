import re
import shutil
from pathlib import Path

import pytest

from keyboard_design.cli import main
from keyboard_design.firmware import build_command, keymap_order, shield_files
from keyboard_design.layout import build_keys
from keyboard_design.schema import SIDES, XIAO_PLUS_GPIO, Design, load

ROOT = Path(__file__).parents[1]
# 刻印とZMKのキーコードの対応(英字と数字は規則どおりなので省く)
CODES = {
    "Esc": "ESC", "Tab": "TAB", "Ctrl": "LCTRL", "GUI": "LGUI", "Alt": "LALT", "`": "GRAVE",
    "-": "MINUS", "=": "EQUAL", ";": "SEMI", "'": "SQT", ",": "COMMA", ".": "DOT", "/": "FSLH",
    "[": "LBKT", "]": "RBKT", "\\": "BSLH", "Space": "SPACE", "Del": "DEL", "Bksp": "BSPC",
    "Enter": "RET",
}  # fmt: skip


@pytest.fixture(scope="module")
def design():
    return load(ROOT / "config")


@pytest.fixture(scope="module")
def halves(design):
    return {s: build_keys(design.layout, s) for s in SIDES}


@pytest.fixture(scope="module")
def files(design, halves):
    return shield_files(design, halves)


def expected_binding(key):
    if key.legend in ("Lower", "Raise"):
        return f"&mo {key.legend.upper()}"
    if key.legend == "Shift":
        return "&kp LSHFT" if key.side == "left" else "&kp RSHFT"
    text = key.legend
    return "&kp " + CODES.get(text, f"N{text}" if text.isdigit() else text)


def test_keymap_matches_printed_legends(halves):
    text = (ROOT / "firmware/config/lotus_proto.keymap").read_text(encoding="utf-8")
    layers = re.findall(r"bindings = <(.*?)>;", text, re.S)
    parsed = [[" ".join(b.split()) for b in re.findall(r"&[^&]+", layer)] for layer in layers]
    assert [len(layer) for layer in parsed] == [60, 60, 60]
    assert parsed[0] == [expected_binding(k) for k in keymap_order(halves)]


def test_matrix_transform_and_pins(design, halves, files):
    dtsi = files["boards/shields/lotus_proto/lotus_proto.dtsi"]
    cells = [(int(r), int(c)) for r, c in re.findall(r"RC\((\d+),(\d+)\)", dtsi)]
    assert set(cells) == {(r, c) for r in range(5) for c in range(12)} and len(cells) == 60
    for key, (row, col) in zip(keymap_order(halves), cells, strict=True):
        assert (row, col) == (key.matrix[0], key.matrix[1] + (6 if key.side == "right" else 0))
    col_block, row_block = re.search(r"col-gpios(.*?);\s*row-gpios(.*?);", dtsi, re.S).groups()
    matrix = design.electronics.matrix
    assert [f"D{n}" for n in re.findall(r"xiao_d (\d+)", col_block)] == matrix.columns
    assert [f"D{n}" for n in re.findall(r"xiao_d (\d+)", row_block)] == matrix.rows


@pytest.mark.parametrize(("direction", "pulls"), [("col2row", (0, 5)), ("row2col", (6, 0))])
def test_pull_downs_are_on_sensed_side(design, halves, direction, pulls):
    raw = design.model_dump()
    raw["electronics"]["matrix"]["diode_direction"] = direction
    files = shield_files(Design.model_validate(raw), halves)
    dtsi = files["boards/shields/lotus_proto/lotus_proto.dtsi"]
    assert f'diode-direction = "{direction}";' in dtsi
    blocks = re.search(r"col-gpios(.*?);\s*row-gpios(.*?);", dtsi, re.S).groups()
    assert tuple(b.count("GPIO_PULL_DOWN") for b in blocks) == pulls


def test_physical_layout_matches_design(design, halves, files):
    dtsi = files["boards/shields/lotus_proto/lotus_proto.dtsi"]
    rows = re.findall(r"key_physical_attrs 100 100 (\d+) (\d+) \(?(-?\d+)\)? (\d+) (\d+)", dtsi)
    keys = keymap_order(halves)
    assert len(rows) == len(keys)
    first = {}
    for key, row in zip(keys, rows, strict=True):
        x, y, rot, cx, cy = map(int, row)
        assert (x + 50, y + 50, rot) == (cx, cy, round(key.rotation * 100)), key.id
        base, bx, by = first.setdefault(key.side, (key, cx, cy))
        pitch = design.layout.pitch_mm
        assert (cx - bx, cy - by) == pytest.approx(
            ((key.x - base.x) / pitch * 100, (key.y - base.y) / pitch * 100), abs=1.01
        ), key.id


def with_keyboard(design, **changes):
    raw = design.model_dump()
    raw["keyboard"] |= changes
    return Design.model_validate(raw)


@pytest.mark.parametrize("central", SIDES)
def test_only_central_half_gets_central_role(design, halves, central):
    changed = with_keyboard(design, split={"link": "ble", "central": central})
    text = shield_files(changed, halves)["boards/shields/lotus_proto/Kconfig.defconfig"]
    blocks = dict(re.findall(r"^if (.*?)\n(.*?)^endif", text, re.M | re.S))
    settings = {
        condition: dict(re.findall(r"config (\w+)\n    default (.*)", body))
        for condition, body in blocks.items()
    }
    assert settings == {
        f"SHIELD_LOTUS_PROTO_{central.upper()}": {
            "ZMK_KEYBOARD_NAME": '"Lotus Proto"',
            "ZMK_SPLIT_ROLE_CENTRAL": "y",
        },
        "SHIELD_LOTUS_PROTO_LEFT || SHIELD_LOTUS_PROTO_RIGHT": {"ZMK_SPLIT": "y"},
    }


def test_right_half_uses_shifted_columns(files):
    root = "boards/shields/lotus_proto/lotus_proto"
    assert "col-offset = <6>" in files[f"{root}_right.overlay"]
    assert "col-offset" not in files[f"{root}_left.overlay"]


@pytest.mark.parametrize("central", SIDES)
@pytest.mark.parametrize("hosts", [["ble"], ["ble", "usb"]])
def test_usb_is_only_on_central_when_requested(design, central, hosts):
    split = {"link": "ble", "central": central}
    changed = with_keyboard(design, split=split, host_connections=hosts)
    for side in SIDES:
        command = build_command(changed, Path("/r"), Path("/m"), side)
        expected = "y" if side == central and "usb" in hosts else "n"
        assert [a for a in command if "ZMK_USB" in a] == [f"-DCONFIG_ZMK_USB={expected}"]


def test_long_bluetooth_name_is_rejected(design, halves):
    with pytest.raises(ValueError, match="15文字"):
        shield_files(with_keyboard(design, name="lotus-proto-2026"), halves)


def test_plus_only_pins_need_another_board(design, halves):
    matrix = design.electronics.matrix.model_copy(update={"rows": ["D6", "D7", "D8", "D9", "D11"]})
    assert "D11" in XIAO_PLUS_GPIO
    changed = design.model_copy(
        update={"electronics": design.electronics.model_copy(update={"matrix": matrix})}
    )
    with pytest.raises(ValueError, match="D11"):
        shield_files(changed, halves)


@pytest.mark.parametrize("bad_pin", [False, True])
def test_failed_build_leaves_no_old_firmware(tmp_path, capsys, bad_pin):
    """ZMKがない場合も、シールド定義の生成に失敗する場合も、古いUF2を残さない。"""
    shutil.copytree(ROOT / "config", tmp_path / "config")
    if bad_pin:
        path = tmp_path / "config/electronics.yaml"
        text = path.read_text(encoding="utf-8").replace("D9, D10]", "D9, D11]")
        path.write_text(text, encoding="utf-8")
    out = tmp_path / "output/firmware"
    out.mkdir(parents=True)
    for side in SIDES:
        (out / f"lotus_proto_{side}.uf2").write_bytes(b"old")
    assert main(["--root", str(tmp_path), "build", "firmware"]) == 1
    assert ("D11" if bad_pin else "west update") in capsys.readouterr().err
    assert list(out.glob("*.uf2")) == []
