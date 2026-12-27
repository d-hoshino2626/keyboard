"""設計作業のCLI。"""

import argparse
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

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


def _layout_files(design: Design, halves: dict[Side, list[Key]]) -> dict[str, bytes]:
    return {
        "print_1to1_a4.pdf": print_pdf(design, halves),
        "overview.svg": overview_svg(design, halves).encode(),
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
    args = parser.parse_args(argv)

    if args.command == "generate" and args.target not in ("layout", "mechanical"):
        print(f"generate {args.target} は未実装です", file=sys.stderr)
        return 2
    try:
        design, halves = _load_checked(args.root)
        for side in SIDES:
            print(f"{side}: {len(halves[side])}キー、重複と干渉なし")
        if args.command == "generate":
            if args.target == "layout":
                files = _layout_files(design, halves)
            else:
                files = _mechanical_files(design, halves, args.root)
            out = args.root / "output" / args.target
            _write_all(out, files)
            for name in files:
                print(f"生成: {out / name}")
        else:
            _check_switch_hole(design, halves, args.root)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as e:
        print(f"エラー:\n{e}", file=sys.stderr)
        return 1
    return 0
