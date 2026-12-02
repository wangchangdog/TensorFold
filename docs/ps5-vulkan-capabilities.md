# PS5 Vulkan capability 判定（Phase 2）

対象ソース: `7d42a02b7e4a`。`engines/vulkan_tf/src/gpu.zig`と生成SPIR-Vの条件を調べ、PS5実機のfeature/propertyと照合した。表の「未対応時の分類」は別GPUで条件を満たさない場合の扱いを示す。

## 2026-12-02の実機確認

AMD GFX1013 / RADV 26.0.8 / Vulkan 1.4.335で、Buffer Device Address、Timeline Semaphore、FP16/Int8、Integer Dot Product、Synchronization2、Sparse buffer residency/aliasingのfeatureはtrueだった。Cooperative Matrix/WMMAとハードウェアBF16はTensorFoldで利用不可と判定された。

subgroupの既定値は64だが、サイズ制御範囲は32〜64。`bench` の実際のGEMVとGQAパイプラインはsubgroupSize=32で生成され、CPU参照値比較に成功した。BF16 GEMVも既存の変換経路で成功している。計算キューfamily 0は1本で転送と共用、shared memory上限は65,536 bytes、maxStorageBufferRangeは4,294,967,295 bytes。

未変更版 `bench --device 0` は0 failures。WMMA項目のスキップは既存フォールバックによる正常な分岐。この演算テスト自体はSparse KVやモデル全体の低ビット保持を証明しない。後続のBonsai試験ではraw expert importを実装し、Paged KVは環境変数`VULKAN_TF_INK2_PAGED_KV=1`を指定した短い生成で成功、通常KVと60-tokenの出力が一致した。長文Paged KVは未検証。

| 機能 | 実装上の条件 | 実機での確認 | 未対応時の分類 |
|---|---|---|---|
| Vulkan 1.2 | loader/device とも最低 1.2 | device 1.4.335 / loader 1.4.341 | 追加実装が必要（起動不可） |
| Buffer Device Address | Vulkan 1.2 feature が false なら `Unsupported` | true、実GPU演算成功 | 追加実装が必要 |
| Timeline Semaphore | Vulkan 1.2 feature が false なら `Unsupported` | true、実GPU演算成功 | 追加実装が必要 |
| Shader Float16 / Int8 | feature を要求可能なときだけ有効化。SPIR-VはFP16型と整数/量子化データを使う | FP16/Int8 true、FP16と低ビット演算成功 | 不可なら実機でパイプライン生成まで確認。代替算術の明示的選択は未確認 |
| Integer Dot Product | feature は有効化するが、対象SPIR-Vに dot-product capability の必須経路は見つからない | true、今回のrawカーネルは必須としない | 推論に不要な任意機能 |
| Cooperative Matrix / WMMA | 16x16x16 の subgroup FP16xFP16→FP32/FP16 または I8→I32 の property と feature が揃う時だけ有効化 | 利用不可、SIMD演算テスト成功 | 利用不可だが既存フォールバックで対応可能（`--no-wmma`） |
| BF16 | `VK_KHR_shader_bfloat16` と `shaderBFloat16Type` が揃う時のみ有効化 | hardware BF16不可、既存BF16 GEMV成功 | 利用不可だが既存のソフトウェア変換/非BF16経路で対応可能。性能・対象重みは別途確認 |
| Subgroup Size Control | core 1.3、または EXT と compute stage property/feature が必要 | 32〜64、computeで32指定成功 | 制御自体は任意。主要カーネルは Wave32 前提なので、実効 subgroup=32 または32指定可を実測し、満たせなければ追加実装が必要 |
| Wave32 / Wave64 | `reduceWave32` 等のSPIR-V subgroup演算を使用 | 既定64、主要カーネルは32で成功 | Wave32 非対応は追加実装が必要。Wave64は必須ではない |
| Synchronization2 | core 1.3、または KHR feature 時に有効化。無い場合は legacy submit に分岐 | core 1.4 / feature true | 利用不可だが既存フォールバックで対応可能 |
| Sparse buffer residency/aliasing | compute queueの sparse bit と3 feature が揃う時だけ paged KV を有効化 | sparse queue bitと3 featureはtrue。Paged KVは別試験 | 利用不可だが通常KV経路で対応可能 |
| Storage buffer alignment / max allocation | `maxMemoryAllocationSize` とメモリ要件を使用し、16-byteへ切上げ | max allocation 4 GiB、storage offset alignment 4 bytes | 小さければモデル/文脈を縮小。単一割当超過を分割する実装は必要 |
| Workgroup / shared memory | SPIR-V workgroup arrays と barrier を利用する | local最大1024各軸/1024 invocations、shared 64 KiB | 下回る場合は該当カーネルの追加実装が必要 |
| compute / transfer queue | compute は必須、専用transferは任意 | compute/transfer共用family 0、queue 1本 | 専用transferなしは既存共有キュー経路で対応可能 |

## 昇格したコア機能の扱い

名前だけで判断しない。`gpu.zig` は device API 1.3 なら `VkPhysicalDeviceVulkan13Features`、それ未満では `VK_KHR_synchronization2` と `VK_EXT_subgroup_size_control` の extension struct を使う。したがって、確認記録には API version、extension列挙、feature flag、compute stage property を同じデバイスについて残す。

## SPIR-V と起動可否

SPIR-VはZigから直接生成され、cooperative matrix capability/extension はWMMAを選んだ場合にのみ追加される。WMMA不可で全体を拒否しない設計だが、BDA と timeline semaphore は論理デバイス生成前の必須条件である。`vulkan_tf info` が成功してもカーネル生成・実行までは証明しないため、未変更版の`bench`と小型モデルの実機生成を行い成功した。
