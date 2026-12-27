"""設計作業のCLI。"""

import argparse
import shutil
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

from . import firmware, trial_pcb
from .drawing import overview_svg, print_pdf
from .layout import Key, build_keys, find_problems, hole_keys
from .schema import SIDES, Design, Side, load


def _load_checked(root: Path) -> tuple[Design, dict[Side, list[Key]]]:
    design = load(root / "config")
    halves = {side: build_keys(design.layout, side) for side in SIDES}
    problems = [f"{side}: {p}" for side in SIDES for p in find_problems(halves[side])]
    if problems:
        raise ValueError("\n".join(problems))
    return design, halves


def _write_all(out: Path, files: dict[str, bytes]) -> None:
    """すべて書き込む。途中で失敗したら元に戻し、新旧の生成物を混在させない。"""
    out.mkdir(parents=True, exist_ok=True)
    old = {name: (out / name).read_bytes() for name in files if (out / name).is_file()}
    done = []
    try:
        for name, data in files.items():
            tmp = out / f".{name}.tmp"
            try:
                tmp.write_bytes(data)
                tmp.replace(out / name)
            finally:
                tmp.unlink(missing_ok=True)
            done.append(name)
    except OSError:
        for name in done:
            if name in old:
                (out / name).write_bytes(old[name])
            else:
                (out / name).unlink()
        raise


def _generate_shield(design: Design, halves: dict[Side, list[Key]], root: Path) -> Path:
    module = root.resolve() / "output" / "firmware" / "module"
    if module.exists():
        shutil.rmtree(module)  # 設計から消えたファイルを残さない
    for name, text in firmware.shield_files(design, halves).items():
        (module / name).parent.mkdir(parents=True, exist_ok=True)
        (module / name).write_text(text, encoding="utf-8")
    print(f"生成: {module}")
    return module


def _layout_files(design: Design, halves: dict[Side, list[Key]]) -> dict[str, bytes]:
    return {
        "print_1to1_a4.pdf": print_pdf(design, halves),
        "overview.svg": overview_svg(design, halves).encode(),
    }


def _trial_pcb_files(design: Design, halves: dict[Side, list[Key]], root: Path):
    from .plate import load_switch_hole, step_bytes

    hole = load_switch_hole(design.plate, root)
    left = halves["left"]
    plate = trial_pcb.trial_plate(design, left, hole.opening)
    name = trial_pcb.NAME
    return {
        f"{name}.kicad_pcb": trial_pcb.board_text(design, left).encode(),
        f"{name}.kicad_pro": trial_pcb.project_text().encode(),
        f"{name}_plate.step": step_bytes(plate, f"{name}_plate"),
    }


def _mechanical_files(design: Design, halves: dict[Side, list[Key]], root: Path):
    from .plate import build_plate, load_switch_hole, step_bytes  # CADの読み込みは遅い

    hole = load_switch_hole(design.plate, root)
    files = {}
    for side in SIDES:
        part = build_plate(design.plate, hole, halves[side])
        size = part.bounding_box().size
        print(f"{side}: プレート {size.X:.1f} x {size.Y:.1f} x {size.Z:.1f} mm")
        files[f"plate_{side}.step"] = step_bytes(part, f"plate_{side}")
    return files


def _check_switch_hole(design: Design, halves: dict[Side, list[Key]], root: Path) -> None:
    from .plate import load_switch_hole

    hole = load_switch_hole(design.plate, root)
    for side in SIDES:
        hole_keys(halves[side], hole.width, hole.height)
    print(f"スイッチ穴: {hole.width:.2f} x {hole.height:.2f} mm、穴どうしの重なりなし")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="keyboard")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="リポジトリのルート")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="設定ファイルと配列の制約を検証")
    generate = sub.add_parser("generate", help="設計データを生成")
    generate.add_argument("target", choices=["layout", "pcb", "mechanical", "firmware"])
    build = sub.add_parser(
        "build", help="ファームウェアのビルド、または試作基板の検査と製造データの出力"
    )
    build.add_argument("target", choices=["firmware", "pcb"])
    build.add_argument("--side", choices=SIDES, help="省略すると左右両方")
    args = parser.parse_args(argv)
    if args.command == "build" and args.target == "pcb" and args.side:
        parser.error("試作基板は左手側だけなので、--side は指定できません")

    try:
        sides = [args.side] if getattr(args, "side", None) else list(SIDES)
        if args.command == "build" and args.target == "firmware":
            firmware.remove_old_firmware(args.root, sides)
        if args.command in ("generate", "build") and args.target == "pcb":
            trial_pcb.remove_production_data(args.root / "output" / "pcb")
        design, halves = _load_checked(args.root)
        for side in SIDES:
            print(f"{side}: {len(halves[side])}キー、重複と干渉なし")
        if args.command == "generate":
            if args.target == "layout":
                files = _layout_files(design, halves)
            elif args.target == "pcb":
                files = _trial_pcb_files(design, halves, args.root)
            elif args.target == "mechanical":
                files = _mechanical_files(design, halves, args.root)
            else:
                _generate_shield(design, halves, args.root)
                return 0
            out = args.root / "output" / args.target
            _write_all(out, files)
            for name in files:
                print(f"生成: {out / name}")
        elif args.command == "build" and args.target == "pcb":
            out = args.root.resolve() / "output" / "pcb"
            _write_all(out, _trial_pcb_files(design, halves, args.root))
            for path in trial_pcb.check_and_export(out / f"{trial_pcb.NAME}.kicad_pcb"):
                print(f"生成: {path}")
            print("DRC: 問題なし")
        elif args.command == "build":
            module = _generate_shield(design, halves, args.root)
            for path in firmware.build(design, args.root.resolve(), module, sides):
                print(f"生成: {path}")
        else:
            _check_switch_hole(design, halves, args.root)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as e:
        print(f"エラー:\n{e}", file=sys.stderr)
        return 1
    return 0
