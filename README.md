# keyboard

左右分割の無線キーボードの設計リポジトリ。現在は、Lotus配列(Lotus 58とは別の配列)の60キーの配列案、Lofree Hadesをはめるプレート、4キー分の試作基板、ZMKファームウェアのビルドまで。実機では未確認。

- 要求仕様: [init.md](init.md)
- 設計判断: [docs/design_decisions.md](docs/design_decisions.md)
- **はじめに(環境の用意)**: [docs/getting_started.md](docs/getting_started.md)
- ツールの版とファームウェアのビルド: [docs/toolchain.md](docs/toolchain.md)
- マイコン単体での動作確認: [docs/bench_test.md](docs/bench_test.md)
- 試作基板: [docs/trial_pcb.md](docs/trial_pcb.md)
- 座標系: [docs/coordinate_system.md](docs/coordinate_system.md)

## 使い方

[uv](https://docs.astral.sh/uv/) が必要。

```bash
uv run keyboard validate         # 設定、キーの重複、干渉を検証
uv run keyboard generate layout  # 確認用の図を output/layout/ に生成
uv run keyboard generate mechanical  # プレートのSTEPを output/mechanical/ に生成
uv run pytest                    # テスト
```

| 生成物 | 用途 |
|---|---|
| `overview.svg` | 左右の全体図。ブラウザで開く |
| `print_1to1_a4.pdf` | 原寸図。A4横に「実際のサイズ(100%)」で印刷し、手を置いて確認する |
| `plate_left.step`、`plate_right.step` | スイッチをはめるプレート。上面がキーキャップ側。3D CADで開く |

配列を変えるときは `config/layout.yaml`、プレートを変えるときは `config/plate.yaml` を編集し、スイッチ穴の形を変えるときは `mechanical/switch_hole/` のSTEPを差し替えて、生成し直す。`output/` は直接編集しない。
