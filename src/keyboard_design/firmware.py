"""共通設計データからZMKのシールド定義を作り、左右のファームウェアをビルドする。"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .layout import Key
from .schema import SIDES, Design, Side

# 通常版XIAO nRF52840の定義。D0〜D10はPlusと同じピンなので使える(docs/technical_research.md)
BOARD = "xiao_ble//zmk"
BOARD_PINS = {f"D{n}" for n in range(11)}
HALF_GAP_U = 3  # ZMK Studioの表示で左右を離す距離。設計値ではない


def shield_name(design: Design) -> str:
    return design.keyboard.name.replace("-", "_")


def keymap_order(halves: dict[Side, list[Key]]) -> list[Key]:
    """キーマップに書く順。段ごとに、左手側から右手側へ、図で見た左から右に並べる。"""
    keys = [k for side in SIDES for k in halves[side]]
    return sorted(keys, key=lambda k: (k.matrix[0], SIDES.index(k.side), k.x))


def _physical_layout(design: Design, keys: list[Key]) -> str:
    pitch = design.layout.pitch_mm
    left = [k for k in keys if k.side == "left"]
    x0 = min(k.x for k in left) - pitch  # 傾いたキーがはみ出さないよう1u余分にとる
    y0 = min(k.y for k in keys) - pitch
    mirror = 2 * max(k.x for k in left) + (HALF_GAP_U + 1) * pitch
    rows = []
    for k in keys:
        x = k.x if k.side == "left" else k.x + mirror
        cx, cy = round((x - x0) / pitch * 100), round((k.y - y0) / pitch * 100)
        rot = round(k.rotation * 100)
        angle = f"({rot})" if rot < 0 else f"{rot}"
        rows.append(f"<&key_physical_attrs 100 100 {cx - 50} {cy - 50} {angle} {cx} {cy}>")
    return "\n            , ".join(rows)


def shield_files(design: Design, halves: dict[Side, list[Key]]) -> dict[str, str]:
    """ZMKモジュールのファイル名と内容。"""
    name, matrix = shield_name(design), design.electronics.matrix
    unsupported = [p for p in matrix.rows + matrix.columns if p not in BOARD_PINS]
    if unsupported:
        raise ValueError(f"{BOARD} の定義にないピンです: {', '.join(unsupported)}")
    keys, n_cols = keymap_order(halves), len(matrix.columns)
    transform = " ".join(
        f"RC({k.matrix[0]},{k.matrix[1] + (n_cols if k.side == 'right' else 0)})" for k in keys
    )

    def gpios(pins: list[str], *, sensed: bool) -> str:
        flags = "(GPIO_ACTIVE_HIGH | GPIO_PULL_DOWN)" if sensed else "GPIO_ACTIVE_HIGH"
        return "\n            , ".join(f"<&xiao_d {p[1:]} {flags}>" for p in pins)

    col2row = matrix.diode_direction == "col2row"
    note = "自動生成。直接編集せず、config/ を変えて keyboard generate firmware を実行する"
    root = f"boards/shields/{name}"
    files = {
        "zephyr/module.yml": f"# {note}\nname: {name}\nbuild:\n  settings:\n    board_root: .\n",
        f"{root}/{name}.dtsi": f"""/* {note} */
#include <dt-bindings/zmk/matrix_transform.h>
#include <physical_layouts.dtsi>

/ {{
    chosen {{
        zmk,physical-layout = &physical_layout0;
    }};

    default_transform: keymap_transform_0 {{
        compatible = "zmk,matrix-transform";
        rows = <{len(matrix.rows)}>;
        columns = <{2 * n_cols}>;
        map = <{transform}>;
    }};

    kscan0: kscan {{
        compatible = "zmk,kscan-gpio-matrix";
        wakeup-source;
        diode-direction = "{matrix.diode_direction}";
        col-gpios
            = {gpios(matrix.columns, sensed=not col2row)}
            ;
        row-gpios
            = {gpios(matrix.rows, sensed=col2row)}
            ;
    }};

    physical_layout0: physical_layout_0 {{
        compatible = "zmk,physical-layout";
        display-name = "Default";
        transform = <&default_transform>;
        kscan = <&kscan0>;
        keys  // w h x y rot rx ry
            = {_physical_layout(design, keys)}
            ;
    }};
}};
""",
        f"{root}/{name}_left.overlay": f'/* {note} */\n#include "{name}.dtsi"\n',
        f"{root}/{name}_right.overlay": f"""/* {note} */
#include "{name}.dtsi"

&default_transform {{
    col-offset = <{n_cols}>;
}};
""",
    }
    symbols = {s: f"SHIELD_{name.upper()}_{s.upper()}" for s in SIDES}
    files[f"{root}/Kconfig.shield"] = f"# {note}\n" + "".join(
        f"\nconfig {symbols[s]}\n    def_bool $(shields_list_contains,{name}_{s})\n" for s in SIDES
    )
    title = design.keyboard.name.replace("-", " ").title()
    if len(title) > 15:  # ZMKの既定の設定で使えるBLE機器名の上限
        raise ValueError(f"keyboard.name は15文字以内にしてください: {title}")
    files[f"{root}/Kconfig.defconfig"] = f"""# {note}

if {symbols[design.keyboard.split.central]}

config ZMK_KEYBOARD_NAME
    default "{title}"

config ZMK_SPLIT_ROLE_CENTRAL
    default y

endif

if {" || ".join(symbols.values())}

config ZMK_SPLIT
    default y

endif
"""
    return files


def remove_old_firmware(root: Path, sides: list[Side]) -> None:
    """ビルドや定義の生成に失敗したとき、古い設計のUF2を誤って書き込まないように消しておく。"""
    for side in sides:
        for path in (root / "output" / "firmware").glob(f"*_{side}.uf2"):
            path.unlink()


def build_command(design: Design, root: Path, module: Path, side: Side) -> list[str]:
    workspace = root / "firmware"
    # west zephyr-export(ユーザー全体の設定を変える)を使わずにZephyrの場所を伝える
    zephyr = workspace / "zephyr" / "share" / "zephyr-package" / "cmake"
    keyboard = design.keyboard
    usb = side == keyboard.split.central and "usb" in keyboard.host_connections
    command = [sys.executable, "-m", "west", "build", "-p", "-s", "zmk/app"]
    command += ["-d", str(root / "output" / "firmware" / "build" / side), "-b", BOARD, "--"]
    command += [f"-DSHIELD={shield_name(design)}_{side}", f"-DZMK_CONFIG={workspace / 'config'}"]
    command += [f"-DZMK_EXTRA_MODULES={module}", f"-DZephyr_DIR={zephyr}"]
    # USBのキー入力はCentral側だけ。ボード定義の既定値が有効なので明示する
    command += [f"-DCONFIG_ZMK_USB={'y' if usb else 'n'}"]
    return command


def build(design: Design, root: Path, module: Path, sides: list[Side]) -> list[Path]:
    """westでビルドし、書き込み用のUF2を output/firmware/ に置く。"""
    name, workspace = shield_name(design), root / "firmware"
    output = root / "output" / "firmware"
    targets = {side: output / f"{name}_{side}.uf2" for side in sides}
    if not (workspace / "zmk" / "app").is_dir():
        raise ValueError("ZMKがありません。docs/toolchain.md の手順で west update してください")
    if "ZEPHYR_SDK_INSTALL_DIR" not in os.environ:
        raise ValueError("ZEPHYR_SDK_INSTALL_DIR に Zephyr SDK の場所を設定してください")
    for side, target in targets.items():
        if subprocess.run(build_command(design, root, module, side), cwd=workspace).returncode:
            raise ValueError(f"{side} のファームウェアのビルドに失敗しました")
        shutil.copyfile(output / "build" / side / "zephyr" / "zmk.uf2", target)
    return list(targets.values())
