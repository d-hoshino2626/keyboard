# ツールチェーン

## ファームウェアのビルド

環境を初めて用意するときは、[getting_started.md](getting_started.md)の手順に従う。この文書には、版の一覧と個別の手順を書く。

Ubuntu 24.04(クラウド環境)で確認した。WSL2の実機と、Windows上での直接のビルドは確認していない。

| ツール | 版 | 固定している場所 |
|---|---|---|
| ZMK | commit 603bc3c(2026-12-06) | `firmware/config/west.yml` |
| Zephyr(ZMKの修正版) | commit 10ba6d0(v4.1.0+zmk-fixes) | `firmware/config/west.yml` |
| Zephyr SDK | 0.17.0(minimal + arm-zephyr-eabi) | この文書 |
| west などのPythonパッケージ | `uv.lock` | `firmware` グループ |

ほかに `cmake`、`ninja`、`git` が必要。`device-tree-compiler` は警告の確認に使う(なくてもビルドできる)。

### 準備(初回だけ)

[Zephyr SDK 0.17.0](https://github.com/zephyrproject-rtos/sdk-ng/releases/tag/v0.17.0) から、`zephyr-sdk-0.17.0_linux-x86_64_minimal.tar.xz` と `toolchain_linux-x86_64_arm-zephyr-eabi.tar.xz` を取得し、後者は前者を展開したフォルダーの中に展開する。`sha256.sum` で検証する。

ZMKとZephyrを取得する(約3GB)。以下のコマンドは、すべてリポジトリのルートで実行する。

```bash
(cd firmware && uv run --group firmware west init -l config)
```

```bash
(cd firmware && uv run --group firmware west update --fetch-opt=--filter=tree:0)
```

### ビルド

```bash
ZEPHYR_SDK_INSTALL_DIR=<SDKの場所> uv run --group firmware keyboard build firmware
```

`--side left` または `--side right` で片側だけビルドできる。書き込み用のファイルは `output/firmware/lotus_proto_left.uf2` と `lotus_proto_right.uf2` にできる。

USBのキー入力は、Central側(現在は左手側)だけで有効になる。`config/keyboard.yaml` の `host_connections` から `usb` を外すと、両側で無効になる。

### 設定の消去用ファーム

左右のペアリングをやり直すときに両方へ書き込む、ZMK標準の `settings_reset` は次の2つのコマンドで `output/firmware/settings_reset.uf2` に作る。

```bash
(cd firmware && ZEPHYR_SDK_INSTALL_DIR=<SDKの場所> uv run --group firmware west build -p -s zmk/app -d ../output/firmware/build/reset -b xiao_ble//zmk -- -DSHIELD=settings_reset -DZephyr_DIR="$PWD/zephyr/share/zephyr-package/cmake")
```

```bash
cp output/firmware/build/reset/zephyr/zmk.uf2 output/firmware/settings_reset.uf2
```

## ファイルの役割

| 場所 | 種類 |
|---|---|
| `firmware/config/lotus_proto.keymap` | 手書きのキーマップ |
| `firmware/config/west.yml` | ZMKの版の指定 |
| `output/firmware/module/` | `config/` から自動生成するZMKのシールド定義 |
