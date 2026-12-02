# PS5 UMA / Vulkan メモリ分析

対象ソース: `7d42a02b7e4a`。2026-12-02に初期実機値を取得した。

## 初期実測

AMD GPUのdevice-local heapは5.03 GiB、budgetは約4.89 GiB。non-device-local heapは2.52 GiB、budgetは約2.45 GiB。両usageはプローブ時0だった。DRMのVRAM totalは512 MiB、GTT totalは約7.05 GiBであり、Vulkanのheap値とは異なる。OSのMemTotal約14.1 GiBを単純にGPU予算として扱わない。

TensorFoldはUMA=true、external host memory import対応、最大単一割当4 GiBと判定した。256 KiBの外部host memory importを用いたGPU演算テストは成功した。ただし、モデル全体のzero-copy、ピークメモリ削減、6〜8GBモデルの実行を証明するものではない。

この初期budgetでは約13.64 GiBのQK4重みをdevice-localへ常駐させる計画は成立しない。低ビット保持経路やhost importの検証が必要になる。OS・Mesa・起動設定は変更していない。

## Bonsaiの低ビット保持の初回実測

追加実装ではQ1/Q2 expertを18-byteブロックのまま保持し、テンソル単位に整列したhost領域をimportした。raw expertは4.81 GiB、全重みは5.70 GiBで、QK4全量化の約13.64 GiBを避けた。通常dense tensorは既存の再パックを使い、この経路では.vktfを読み書きしない。

512文脈の短い生成で、観測したプロセスRSS/HWM最大は5,620,252,672 bytes（5.23 GiB）、最小MemAvailableは7,208,316,928 bytes（6.71 GiB）。DRMのシステム全体で観測した最大VRAM usedは528,138,240 bytes、GTT usedは6,815,772,672 bytes。VmSwapは0。終了後はDRM使用量が開始値へ戻った。200ms間隔の観測であり、全割当の厳密なピークやVulkanプロセス別heap usageとは呼ばない。

1024トークンの一括PrefillはGPUリングtimeoutで停止した。MemAvailableは約6.6 GiBを保っていたが、これだけでGPUメモリの余裕を保証しない。カーネルログにring timeoutとreset成功があり、VM fault/OOMは見当たらなかった。低ビットGEMV経路に限り、1回の送信を32トークンへ分割し、128〜4096の全段階と5,145-tokenの文章生成が成功した。OSのwatchdogやTTM/GTT設定は変更していない。

分割版の4096-token試験では、観測RSS/HWM最大5,562,314,752 bytes、最小MemAvailable 7,659,421,696 bytes、DRM GTT used最大6,259,281,920 bytes。scratchの実効rowsも32となり、既定chunkの短い試験よりGTT使用量が減った。別のllama.cpp試験ではMemAvailableが5.38 GiBあっても、4K・ubatch 512でGPU submissionのメモリ不足となった。システム空きメモリをGPUの確保可能量と同一視しない実例である。

## 数値の区別

1. `MemTotal` と swap はOS全体の余力であり、Vulkanが確保できる量ではない。
2. DRMの `mem_info_vram_*` と `mem_info_gtt_*` はamdgpu側の観測である。UMAではVRAM/GTTの解釈を離散GPUと混同しない。
3. Vulkanの device-local heap size、host-visible local heap、`maxMemoryAllocationSize` はTensorFoldの割当形状に直結する。
4. `VK_EXT_memory_budget` の heap budget/usage が読める場合は、実行前・重みロード後・最大文脈到達後を同じheap単位で記録する。拡張名だけ、またはheap sizeだけを空き容量とは呼ばない。

## TensorFold の割当とリスク

- `gpu.Context` はUMAを「integrated GPU かつ device-local + host-visible heapあり」と判定し、該当時はdevice bufferにhost-visible/coherent/cachedを優先する。判定が偽でも通常のdevice-local、最後にhost bufferへのフォールバックがある。
- zero-copy はUMAかつ `VK_EXT_external_memory_host` 時だけ試み、失敗時はdevice bufferへuploadする。`--zero-copy` は成功保証ではなく、実行出力の zero-copy bytes とエラーを記録して判定する。
- Inkling 2 の通常KVは最大文脈まで増設されうる。`ensureGlobalKvCapacity` は文脈の進行で呼ばれるため、ピークは「最終KV」だけでなく、旧・新bufferの重なり、scratch、重み、prefix/draft状態を含む。
- paged KV は sparse residency + aliasing の全条件と `VULKAN_TF_INK2_PAGED_KV=1` が必要な任意最適化である。未対応時は通常KVで正しさを先に確認する。
- `--max-context` は既定8192。Inkling GGUF 経路では `Inkling2Model.initEx` に渡され、通常モデル経路では `Model.init` のKV stride/上限に渡される。開始時に必要以上に大きく設定せず、小さい固定値から段階的に増やす。モデル重みとKVを同時に最大化しない。

## 安全な測定順序

1. probeで静的heap/driver情報と budget/usage の可否を保存する。
2. `vulkan_tf info` で実際に選択されたAMD GPU、UMA、max allocationを保存する。
3. 小型モデルを短い文脈でロードし、前後のbudget/usage・RSS・DRM値を採る。
4. 同じモデルで文脈のみを増やし、失敗時は出力、最大到達token、各heapのbudget/usageを残す。

PS5LMの2026-11-29の「Vulkan空き約11.0 GiB」は別アプリ起動ログであり、TensorFoldの予算、使用量、KV伸長時ピークの根拠にはしない。

Draftの追加重みはDFlash2 407.3 MiB、DSpark 365.0 MiB。初回変換を含む全プロセスRSS/HWM観測は6.74 GB / 6.36 GBとなり、warm実行より増えた。非device-localなhost importも含むため、RSSだけでGPU常駐量を表さない。数値と生ログは`ps5-benchmark.md`の投機的生成節を参照。

## 32Kまでの観測

通常生成の8,543 / 16,703 / 32,343-token入力が正常終了した。32KでRSS/HWM最大5,620,256,768 bytes、最小MemAvailable 6,895,108,096 bytes、DRM GTT used最大7,054,086,144 bytes、VRAM used最大493,580,288 bytes。プロセスVmSwapは0。詳細は`benchmarks/bonsai-long-context.json`とrawの`memory.jsonl`にある。

GTT total 7,568,859,136 bytesに対する余地は約491 MiBで、Draftや複数prefix snapshotを同時に増やす余裕を保証しない。通常KVは8Kから32Kへ段階的に確認し、Paged KVは短文のみ試験した。実行中のVulkan heap budget/usageを継続取得した結果ではなく、DRM全体のサンプル観測である。
