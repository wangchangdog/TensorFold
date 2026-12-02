# InklingのQ1/Q2 expertを再量子化せずUMAで実行する

- 作業日: 2026-12-02
- 作業者: Codex実装・実機検証担当。CPU復号はgpt-5.6-terra / medium。
- 状態: GPU単体、4K合成入力、32,343-tokenまでの情報抽出、DFlash2/DSparkと通常生成の比較に成功。

## 背景

既存Inkling経路は全expertをQK4へ変換し、重みだけで約13.64 GiBを必要とする。PS5 Linuxで観測したdevice-local heap budgetは約4.89 GiBであり、この経路では6〜8GBモデルの容量を維持できない。BonsaiのexpertはGGML Q1_0/Q2_0で、上流起点と確認した最新headの復号器に未対応だった。

## 決定と理由

Q1_0（128要素/18 bytes）とQ2_0（64要素/18 bytes）をCPU復号器に追加する。量子化仕様はMITライセンスのllama.cppを参照し、LSB順の既知値で独立検証する。GPUでは18-byteブロックを直接読み、既存のSiTU、wave32 reduction、route ID、route weight、48訪問の構造を保持する。

各expert tensorを整列したhost領域へ直接読み込み、既存のVK_EXT_external_memory_host実装でimportする。import先とは別のGPUコピーやF32常駐表現を作らない。Vulkan bufferを解放してからhost領域を解放する。単一割当上限を確認し、importできない場合は明示エラーで終了する。

raw expertを従来のpack specから除き、通常のdense tensorは既存経路を使う。raw形式を記述できない既存.vktfキャッシュは、このモデルでは読み書きしない。各層のGU/down形式を個別保持し、QK4/TFQ3/WMMAへ誤ってdispatchしない。片側だけrawの層は現段階で明示拒否する。通常モデルの既存キャッシュと最適化は継続する。

## 検証と影響

Q1/Q2の実形状H=2304、I=1152、2 rows、top-k 8で、CPU binary64参照とGPUのGU/SiTU/down/weighted combineを照合した。Q1の最大絶対誤差はGU 1.63e-7、down 5.30e-8、Q2はGU 3.73e-7、down 1.01e-7。NaN/Infなし。既存演算も失敗ゼロ。chunk分割テストを含むhost testsは188 pass、1 skip。統合後Qwenのgreedy本文も既存版と一致した。

影響はGGUF/DSparkのCPU復号、Inklingの重み所有権とdispatch、低ビットGPUカーネルと実機テストに限定する。OS・起動設定・カーネル・Mesaは変更しない。成功済みバイナリを保持し、別名の候補で検証する。

Bonsai step60（SHA-256 `9032fe8fd4583c1d47dc0a5aada1d3c5b4ffc74f0d3b99d0db4016c9bca1e70d`）は、raw expert 5,159,780,352 bytes、全重み6,121,021,440 bytesで実機文章生成に成功した。初回load 9,410ms、prompt 19 tokens / 45.0 tok/s、decode 60 tokens / 21.0 tok/s。最終回答はHello。生成にはthinking区間と制御トークンも含む。観測RSS/HWM最大5,620,252,672 bytes、最小MemAvailable 7,208,316,928 bytesで、正常終了後にDRMメモリは開始値へ戻った。

最初にchunk=64を指定した試行は既存の設定検証で`InvalidPrefillChunkRows`となり、モデルロード前に終了した。許容値は2048/4096/8192だったため、既定2048へ戻して成功した。設定の許容値自体は変更していない。後続の1024-token試験でGPUリングtimeoutを確認したため、raw expertの実行経路に限り実効chunkを32に制限した。短い19-tokenプロンプトは旧chunk版と生成本文が一致し、128-tokenの分割Prefillも正常終了した。その後128/512/1024/2048/4096の各Prefillと128 decode、および5,145-tokenの情報抽出が成功した。

## 制限

単体演算の一致だけではモデル全体の品質、4K文脈、投機的生成の正しさを証明しない。UMAとexternal host importが必須であり、離散GPU向けstreaming実装やIQ系列の対応は含めない。rawモデルのロードごとの読込み、単純GEMVのPrefill性能は最適化候補。通常KVの32K入力で43.0 tok/s、生成19.0 tok/sを確認した。prefix再利用は563 tokensの実機確認までで、多数snapshotと長文・Draftを同時に増やす条件は未検証。
