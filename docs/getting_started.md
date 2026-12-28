# スタートアップガイド(Windows / Windows + WSL2)

このリポジトリの開発環境を、新しいPCに用意する手順。対象は、IntelまたはAMDのCPU(x64)を載せたWindows 11のPCとする。Arm版のWindowsは、必要なパッケージとSDKが異なるため対象外。

## どちらを選ぶか

| やりたいこと | Windowsだけ | Windows + WSL2 |
|---|---|---|
| 配列の図、プレートのSTEPを作る | できる見込み | できる |
| 試作基板の検査と製造データの出力 | できる見込み | できる |
| **ZMKファームウェアのビルド** | 対象外 | **できる** |
| KiCadや3D CADの画面での確認 | できる | Windows側のアプリを使う |
| マイコンへの書き込み | できる | Windows側で行う |

**おすすめはWindows + WSL2。** コマンドはすべてWSL2で動かし、KiCadの画面、3D CAD、マイコンへの書き込みだけWindowsで行う。ファームウェアを作らないなら、Windowsだけでもよい。

### 確認の状況

2026-12-28時点の状況。

- **A-3〜A-5**: Ubuntu 24.04のクラウド環境で、新しく取得した状態から手順どおりに動くことを確かめた。
- **A-1、A-2、A-6、A-7とB**: 未確認。WindowsとWSL2の実機では、まだ一度も試していない。
- **Windows用のPythonパッケージ**: x64版のWindowsで必要なものがそろうことを、ロックファイル上で確認した。
- うまくいかない所があれば、このガイドを直す。

## A. Windows + WSL2

### A-1. WSL2を入れる

PowerShellを**管理者として**開いて実行し、終わったらPCを再起動する。

```powershell
wsl --install -d Ubuntu-24.04
```

「Ubuntu 24.04」を起動し、画面の案内に従ってユーザー名とパスワードを決める。**ここから先のコマンドは、すべてUbuntuの画面で実行する。**

### A-2. 必要なツールを入れる

```bash
sudo apt update && sudo apt install -y git curl xz-utils cmake ninja-build device-tree-compiler
```

Pythonの環境を管理するuvを入れる。Python本体は、uvが必要な版を自動で用意する。

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Ubuntuの画面を開き直して、`uv --version` で版が表示されることを確かめる。

### A-3. リポジトリを取得する

Windows側(`/mnt/c/...`)ではなく、WSL2のホームに置く。Windows側に置くと、ビルドが非常に遅くなる。

```bash
git clone https://github.com/d-hoshino2626/keyboard.git ~/keyboard
```

非公開リポジトリの場合は、GitHubへのログインが必要になる。[GitHub CLI](https://cli.github.com/)の `gh auth login` を使うと簡単である。

```bash
cd ~/keyboard
```

### A-4. 動作を確かめる

```bash
uv run keyboard validate
```

左右の `30キー、重複と干渉なし` に続いて、最後に `スイッチ穴: 14.00 x 14.00 mm、穴どうしの重なりなし` と表示されれば成功。`エラー:` と出た場合は失敗である。初回はパッケージの取得に数分かかる。

```bash
uv run pytest
```

KiCadを入れる前は、KiCadを使うテスト1件が自動で飛ばされる(`1 skipped`)。

### A-5. ファームウェアをビルドする(必要な場合)

Zephyr SDK 0.17.0を、ホームに展開する(約160MBのダウンロード)。

```bash
cd ~ && curl -LO https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/zephyr-sdk-0.17.0_linux-x86_64_minimal.tar.xz && curl -LO https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/toolchain_linux-x86_64_arm-zephyr-eabi.tar.xz && curl -LO https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/sha256.sum
```

壊れていないかを確かめる。2つのファイルがどちらも `OK` になればよい。

```bash
cd ~ && sha256sum -c sha256.sum --ignore-missing
```

```bash
cd ~ && tar xf zephyr-sdk-0.17.0_linux-x86_64_minimal.tar.xz && tar xf toolchain_linux-x86_64_arm-zephyr-eabi.tar.xz -C zephyr-sdk-0.17.0
```

ZMKとZephyrを取得する(約3GB、数分かかる)。

```bash
(cd ~/keyboard/firmware && uv run --group firmware west init -l config)
```

```bash
(cd ~/keyboard/firmware && uv run --group firmware west update --fetch-opt=--filter=tree:0)
```

左右をビルドする。SDKの場所は、ほかの開発環境に影響しないよう、このコマンドの中だけで指定する。

```bash
cd ~/keyboard && ZEPHYR_SDK_INSTALL_DIR="$HOME/zephyr-sdk-0.17.0" uv run --group firmware keyboard build firmware
```

`output/firmware/` に `lotus_proto_left.uf2` と `lotus_proto_right.uf2` ができれば成功。書き込み方は [bench_test.md](bench_test.md) を参照。

### A-6. KiCad 9を入れる(試作基板を作る場合)

Ubuntu標準のKiCadは古いので、KiCad公式の配布元(PPA)から9系を入れる。

```bash
sudo add-apt-repository -y ppa:kicad/kicad-9.0-releases && sudo apt update && sudo apt install -y --no-install-recommends kicad
```

```bash
cd ~/keyboard && uv run keyboard build pcb
```

最後に `DRC: 問題なし` と表示されれば成功。

### A-7. できたファイルをWindowsで開く

Ubuntuで次を実行すると、エクスプローラーが開く。

```bash
cd ~/keyboard/output && explorer.exe .
```

STEPは3D CADで、`.kicad_pcb` はWindows版のKiCad 9で開ける。`.uf2` は、マイコンをUSBドライブとして表示させてからコピーする。

## B. Windowsだけ

ファームウェアのビルドは対象外とする。必要になったら、Aの環境を追加する。

### B-1. 必要なツールを入れる

PowerShell(管理者でなくてよい)で実行する。

```powershell
winget install --id Git.Git -e
```

```powershell
winget install --id astral-sh.uv -e
```

PowerShellを開き直し、`git --version` と `uv --version` で版が表示されることを確かめる。

### B-2. 取得して確かめる

```powershell
git clone https://github.com/d-hoshino2626/keyboard.git "$HOME\keyboard"
```

```powershell
cd "$HOME\keyboard"
```

```powershell
uv run keyboard validate
```

左右の `30キー、重複と干渉なし` に続いて、最後に `スイッチ穴: 14.00 x 14.00 mm、穴どうしの重なりなし` と表示されれば成功。`エラー:` と出た場合は失敗である。

### B-3. KiCad 9を入れる(試作基板を作る場合)

[KiCadのダウンロードページ](https://www.kicad.org/download/windows/)から9系を入れる。最新版が10以降になっている場合は、以前の版から9.0.xを選ぶ。10以降では動作を確かめていない。

`kicad-cli` の場所を指定してから実行する。別の場所に入れた場合は、パスを読み替える。

```powershell
$env:KICAD_CLI = "C:\Program Files\KiCad\9.0\bin\kicad-cli.exe"
```

```powershell
uv run keyboard build pcb
```

この指定は、開いているPowerShellの中だけで有効である。

## C. AIツール(設計とレビュー)

役割分担は [AGENTS.md](../AGENTS.md) と [CLAUDE.md](../CLAUDE.md) を参照。設計はClaude Code、レビューはCodexが行う。使わない場合は、この章を飛ばしてよい。

### Claude Code

有料プランなどのアカウントが必要。WSL2では次を実行する。

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Windowsだけの場合は、PowerShellで次を実行する。

```powershell
irm https://claude.ai/install.ps1 | iex
```

端末を開き直し、リポジトリのフォルダーで `claude` を実行して、ブラウザでログインする。詳しくは[公式の手順](https://code.claude.com/docs/en/setup)を参照。

### Codex

[Node.js](https://nodejs.org/)のLTS版を入れてから、動作を確認した版を入れる。

```bash
npm install -g @openai/codex@0.180.0
```

```bash
codex login
```

ブラウザが開かない場合は `codex login --device-auth` を使う。表示されたコードは、自分で始めたログインにだけ使い、人に教えない。

レビューは、`main` との差分に対して実行する。

```bash
codex exec review -m gpt-6.3-astra --effort high --base main
```

## よく使うコマンド

| コマンド | 内容 |
|---|---|
| `uv run keyboard validate` | 設定、キーの重複、干渉を検証 |
| `uv run keyboard generate layout` | 配列の全体図と原寸PDF |
| `uv run keyboard generate mechanical` | 左右のプレートのSTEP |
| `uv run keyboard build pcb` | 試作基板の検査、製造データ、STEP |
| A-5の最後のコマンド | 左右のファームウェア(WSL2) |
| `uv run pytest` | テスト |

できたファイルは `output/` に入る。Gitの管理対象外なので、必要なものは別の場所にも保存する。

## 困ったとき

| 症状 | 対処 |
|---|---|
| `uv` が見つからない | 端末を開き直す |
| `ZMKがありません` と表示される | A-5の `west init` と `west update` を実行する |
| `ZEPHYR_SDK_INSTALL_DIR に…` と表示される | A-5の最後のコマンドのように、`ZEPHYR_SDK_INSTALL_DIR=...` を先頭に付けて実行する |
| `kicad-cli がありません` と表示される | A-6またはB-3を確かめる。`KICAD_CLI` で場所を指定できる |
| WSL2での動作が非常に遅い | リポジトリが `/mnt/c/` の下にないか確かめる |
| `west init` が「already initialized」で止まる | 初期化は済んでいるので、`west update` に進む |
