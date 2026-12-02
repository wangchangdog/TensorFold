# PS5 Linux 環境調査（Phase 1）

対象コミット: `7d42a02b7e4a`（2026-12-02）。この文書は TensorFold の実機測定値ではない。PS5 に接続した担当者が `scripts/probe-ps5-linux.sh` を実行してから、出力を根拠として更新する。

## 現状と既知の観測

2026-10-26 の既存 ADR には、別作業として PS5 Linux のユーザー `coro`、kernel `7.2.3`、1920x1080/60 Hz と SSH 到達を記録している。2026-11-29 の PS5LM 記録には、別アプリが Vulkan 総量 12,280,922,112 bytes、空き 11,806,965,760 bytes を報告した記述がある。いずれも TensorFold、現在の Mesa/RADV、現在の空き容量または `VK_EXT_memory_budget` の観測ではないため、本件の適合性判定には使わない。

## 実機で収集するもの

`scripts/probe-ps5-linux.sh OUT_DIR` は、OS、kernel、CPU、PCI/DRM、amdgpu、Mesa/Vulkan、glibc、メモリ・swap、ファイルシステム、開発ツールを `summary.env` と個別の生ログに保存する。`$HOME/models`、`$HOME/.cache`、`/opt/models`、`/mnt`、`/media` は深さを限定してGGUF/safetensors/TFQ3候補を、`$HOME`、`/opt`、`/usr/local` は llama.cpp 実行ファイル候補を読むだけで探索する。すべて読み取りコマンドであり、パッケージ導入、設定変更、GPU負荷生成、モデルロードを行わない。出力先だけは実行者が指定する新規ディレクトリである。

```sh
cd /path/to/TensorFold-ps5-linux
scripts/probe-ps5-linux.sh ./ps5-probe-$(date +%Y%m%d-%H%M%S)
```

実行前に、出力先が機密情報を含まない共有可能な場所か確認する。生ログにはホスト名、マウント、モデルパスが含まれ得るため、外部共有前に確認する。

## 判定時の注意

- UMA の物理RAM、DRM の VRAM/GTT、Vulkan heap size、allocation 上限、`VK_EXT_memory_budget` の budget/usage は別の数値である。モデルの可否は後二者と実際の TensorFold 割当結果で判定する。
- `vulkaninfo` の完全テキストを保存し、`vulkan_heap_budget_usage.txt` に `VK_EXT_memory_budget`、heap budget、heap usage の該当行を抽出する。数値がなければ `requires_vulkan_api_query`、コマンド失敗時は `unknown` とし、値を推測しない。`--json` は実装によって作業ディレクトリへ書き込むため使わない。
- `vulkan_tf info` は選択デバイス、UMA判定、device-local/host-visible heap、最大単一割当、subgroup、WMMA、キューを表示する。lavapipe を避け、GPU名・vendor ID が AMD (`0x1002`) か確認する。
- TensorFold の Linux ビルドは `.zig-version` の Zig 0.17.0 を使用する。ホストとPS5 LinuxのCPU機能が異なる可能性があるため、転送用は `-Dcpu=baseline` を候補とし、PS5実機で起動確認するまで適合と扱わない。
