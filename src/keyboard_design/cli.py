"""設計作業のCLI。"""

import argparse
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

from .drawing import overview_svg, print_pdf
from .layout import Key, build_keys, find_problems
from .schema import SIDES, Design, Side, load


def _load_checked(root: Path) -> tuple[Design, dict[Side, list[Key]]]:
    design = load(root / "config")
    halves = {side: build_keys(design.layout, side) for side in SIDES}
    problems = [f"{side}: {p}" for side in SIDES for p in find_problems(halves[side])]
    if problems:
        raise ValueError("\n".join(problems))
    return design, halves


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="keyboard")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="リポジトリのルート")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="設定ファイルと配列の制約を検証")
    generate = sub.add_parser("generate", help="設計データを生成")
    generate.add_argument("target", choices=["layout", "pcb", "mechanical", "firmware"])
    args = parser.parse_args(argv)

    if args.command == "generate" and args.target != "layout":
        print(f"generate {args.target} は未実装です", file=sys.stderr)
        return 2
    try:
        design, halves = _load_checked(args.root)
        for side in SIDES:
            count = sum(k.kind == "key" for k in halves[side])
            print(f"{side}: {count}キー、重複と干渉なし")
        if args.command == "generate":
            # 片方だけ更新されるのを避けるため、両方できてから書き込む
            svg_data = overview_svg(design, halves).encode()
            pdf_data = print_pdf(design, halves)
            out = args.root / "output" / "layout"
            out.mkdir(parents=True, exist_ok=True)
            svg, pdf = out / "overview.svg", out / "print_1to1_a4.pdf"
            # PDFはビューアーがロックしていることがあるので先に書き、失敗ならSVGも更新しない
            pdf.write_bytes(pdf_data)
            svg.write_bytes(svg_data)
            print(f"生成: {svg}\n生成: {pdf}")
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as e:
        print(f"エラー:\n{e}", file=sys.stderr)
        return 1
    return 0
