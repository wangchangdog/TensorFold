# PS5 Linux 環境調査（Phase 1）

対象エンジンコミット: `7d42a02b7e4a`。2026-12-02 18:12 JSTにPS5 LinuxへSSH接続し、環境プローブと未変更版の `info --device 0` を実行した。

## 今回の実機観測

| 項目 | 結果 |
|---|---|
| OS / kernel / ABI | Ubuntu 26.04.1 LTS / Linux 7.2.3 / x86_64、glibc 2.43 |
| GPU / driver | AMD Cyan Skillfish、PCI 1002:13db、amdgpu |
| Vulkanデバイス | AMD Custom Zen 2 (Oberon) (RADV GFX1013)、GPU0 |
| Mesa / Vulkan | Mesa 26.0.8-1ubuntu0.3、device API 1.4.335、Loader 1.4.341 |
| OSメモリ / swap | 約14 GiB、起動直後available約13 GiB、zram約7 GiB・使用0 |
| DRM VRAM / GTT total | 536,870,912 / 7,568,859,136 bytes |
| Vulkan device-local heap | size 5,403,820,032 bytes、budget 5,251,846,144 bytes、usage 0 |
| Vulkan non-device-local heap | size 2,701,910,016 bytes、budget 2,625,925,120 bytes、usage 0 |
| 最大単一割当 | 4 GiB |
| SSD | 469 GiB、空き約462 GiB（モデル取得前） |
| ツール | git・python3・vulkaninfoあり、zig・pkg-config・curlなし |

heap budget/usageは初期プローブの瞬間値であり、ロード可能なモデルサイズを保証しない。GPU1はllvmpipeなので測定対象から除いた。`info --device 0`、続く `bench --device 0` は実AMD GPUを選択し成功した。

限定探索でLinux側のGGUF/safetensorsは見つからなかった。llama.cpp候補の `ps5-linux-tools/.git/refs/heads/main` は単なるGit参照ファイルであり、実行可能なllama.cpp発見とは扱わない。完全生ログはローカル `.context/tf-ps5/ps5-probe-initial/` に保存した。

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

## 配布元と関連上流

実機の`mesa-vulkan-drivers`はUbuntuの`26.0.8-1ubuntu0.3`、source packageも`mesa`の同版だった。パッケージのcopyrightはMesa配布アーカイブを参照する。RADVは[Mesa上流](https://gitlab.freedesktop.org/mesa/mesa)に含まれる（[公式リポジトリ案内](https://docs.mesa3d.org/repository.html)）。今回の実測はこのUbuntuパッケージを使用し、PS5ネイティブ向けPS5_Vulkanのライブラリと混同しない。

`/proc/version`は7.2.3、ビルド時刻2026-10-25 10:24:35 UTC、GCC 14.2.0、binutils 2.44。関連するPS5 kernelパッチの上流は[ps5-linux/ps5-linux-patches](https://github.com/ps5-linux/ps5-linux-patches)で、7.2.3の公開成果物がある。ただし実機のbuild参照から正確なパッチcommitまでは特定できず、公開版と同一と断定しない。実機の`~/ps5-linux-tools`のoriginは[ps5-linux/ps5-linux-tools](https://github.com/ps5-linux/ps5-linux-tools)。kernel/Mesa/toolsの更新やサービス設定の変更はしていない。
