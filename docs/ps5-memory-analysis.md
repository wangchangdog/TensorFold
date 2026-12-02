# PS5 UMA / Vulkan メモリ分析

対象ソース: `7d42a02b7e4a`。実測値は未取得である。

## 分けて記録する数値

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
