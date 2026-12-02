# PS5 Linux 向け Inkling-2-Mini モデル互換性

## 結論

小型モデルの前段検証では、公式Qwen2.5-1.5B-Instruct Q8_0がPS5実GPUで文章生成と正常終了に成功した。revisionは `91cad51170dc346986eccefdc2dd33a9da36ead9`、サイズ1,894,532,128 bytes、SHA-256は `d7efb072e7724d25048a4fda0a3e10b04bdef5d06b1403a1c93bd9f1240a63c8`。実行時は `qwen2_dense`、重み1,338.3 MiB、QK4化197 tensors、zero-copy 0 MiBと報告された。Q8_0を全層そのまま実行した結果として比較しない。

追加実装では、Bonsai step60のQ1_0/Q2_0を保持したまま実GPUで文章生成に成功した。6,646,124,160 bytesのGGUFに対し、raw expert import 5,159,780,352 bytes、全重み6,121,021,440 bytes。SHA-256は`9032fe8fd4583c1d47dc0a5aada1d3c5b4ffc74f0d3b99d0db4016c9bca1e70d`。32-token分割で4096-token Prefillと128 decodeが正常終了し、5,145-token資料からの情報抽出も正答した。各速度条件は1回であり、反復・8K以上・広い品質評価は継続中。

以下の非対応表は**未変更の起点版**を調べた結果。追加実装のQ1/Q2はCPU復号だけでなく、GU/downのraw GPU演算とUMA importを含む。IQ系列、MXFP4、NVFP4は未対応のまま。

未変更の起点（`7d42a02b7e4a89bb0c8619c97e0444767fc799b5`）では、ローカルにある
Inkling-2-Mini の3本、およびPhase 6で指定された公開4候補の代表GGUFを TensorFold Vulkan で実行できる
根拠はない。調査したファイルはいずれも
`general.architecture=inkling2_loop` であり、TensorFold には48訪問の Inkling 専用ルーターが
ある。しかし専門家テンソルに、同ルーターが入力として復号・QK4/QK3へ再パックできない
`Q1_0`、`Q2_0`、`IQ*`、`MXFP4`、`NVFP4` のいずれかが含まれる。したがって現状の実行可能性は **不可（実機未実行）**
だった。Bonsaiについては必要な追加実装とGPU数値比較を行った後、転送・ロードへ進んだ。

加えて、現行のInkling pack specは全24 layer・128 expertsをQK4/QK4_128へ展開する。公開4候補の
GGUF directoryから読んだ固定形状にこの式を適用すると、量子化型をすべて受理できたとしても、
重みだけで **14,643,514,368 byte（13.64 GiB）** になる。今回のPS5 Linuxの初期device-local heap budgetは約4.89 GiBであり、この再パック形式でdevice-localへ常駐させる予算はない。

これはPS5LM/llama.cpp が同じモデルを動かせないという意味ではない。PS5LM のピンした
llama.cpp（`d2bceda3d`）は Vulkan の `IQ1_S`、`IQ2_XXS`、`IQ2_XS`、`IQ2_S`、`IQ4_NL`
向けパイプラインを持ち、PS5LM 文書には Inkling `UD-Q2_K_XL` のPS5実行記録がある。
TensorFold の対応状況とは分けて扱う。

## 調査方法と制限

- GGUF本体・テンソルpayloadは読まず、既存の `strata_control.gguf_preflight` で先頭から
  最大64 MiBに制限してメタデータとtensor directoryだけを走査した。今回の実測ヘッダ読取は
  11.98 MiB以下である。
- 全量モデルのダウンロード、PS5へのアップロード、ATC、実機操作は行っていない。
- Hugging Face APIは認証なしの公開read-only APIだけを使用した。各候補はAPIのrevision固定URLを
  取得し、代表GGUFは `Range: bytes=0-16777215` のみを取得した。全4件が `206 Partial Content` を
  返し、全量DLはしていない。

## 実在ローカルGGUFのヘッダ結果

|ファイル|ファイルサイズ|tensor数|architecture|専門家テンソルの型|TensorFold Vulkan|
|---|---:|---:|---|---|---|
|`Inkling-2-Mini-Uncensored-AD-IQ2_M.gguf`|8,665,091,680 B (8.07 GiB)|704|`inkling2_loop`|`IQ2_XXS` 24、`IQ4_NL` 8、`Q2_0` 16|不可|
|`Inkling-2-Mini-llama_cpp-Q2_K-9.1GB.gguf`|9,138,403,264 B (8.51 GiB)|744|`inkling2_loop`|`IQ1_S` 6、`IQ2_S` 9、`IQ2_XS` 5、`IQ2_XXS` 4、`MXFP4` 6、`NVFP4` 7、`Q2_0` 11|不可|
|`Inkling-2-Mini-UD-Q2_K_XL.gguf`|9,138,716,608 B (8.51 GiB)|744|`inkling2_loop`|`IQ1_S` 6、`IQ2_S` 11、`IQ2_XS` 2、`IQ2_XXS` 5、`MXFP4` 1、`NVFP4` 11、`Q2_0` 12|不可|

補助テンソルにも BF16/F32/Q4_K/Q5_K/Q6_K/Q8_0 が混在する。第1本は `IQ2_XXS` と
`IQ4_NL` が、第2・第3本は IQ 系に加えて `MXFP4`/`NVFP4` が停止要因である。ファイル名の
`Q2_K` は全tensorが Q2_K であることを保証しない。

## Phase 6の公開候補（revision固定）

以下は Hugging Face API の `sha` とsiblingsのLFS size、および代表GGUFの0〜16 MiBを有界解析した
結果である。型番号は、同梱llama.cppの `ggml.h` enum と照合した（例: `Q2_0=42`、`MXFP4=39`、
`NVFP4=40`、`IQ1_S=19`、`IQ2_S=22`）。従ってファイル名からの推測ではない。

|候補（revision）|代表GGUF / API size|directoryの型内訳|TensorFold受理|PS5 TensorFold判定|
|---|---:|---|---|---|
|[nokeepai Prime](https://huggingface.co/nokeepai/Inkling-2-Mini-Prime-GGUF/tree/17af4d352096489e2a55c45a931058c44591f0f8) `17af4d3`|`IQ2_M` 11,156,525,856 B (10.39 GiB)|F32 478, Q8_0 128, Q5_K 1, IQ4_NL 24, IQ3_S 1, IQ2_S 72|IQ4_NL/IQ3_S/IQ2_Sが不可|不可|
|[drofn 64K](https://huggingface.co/drofn/Inkling-2-Mini-8GB-GGUF/tree/1101a9e52698296910262e191abde703e4f9e2ea) `1101a9e`|`8GB-64K` 6,623,451,456 B (6.17 GiB)|F32 518, Q4_K 144, IQ2_XXS 3, IQ1_S 21, IQ4_XS 2, BF16 32, Q2_0 24|IQ群/Q2_0が不可|不可|
|[kaitchup dondon](https://huggingface.co/kaitchup/Inkling-2-Mini-dondon-GGUF/tree/e151c0c4c8eb09eec1511abe72bc571f8f50cb14) `e151c0c`|`Q2_K_XXS` 6,482,438,688 B (6.04 GiB)|F32 334, Q8_0 132, Q4/5/6_K 80, IQ群 78, BF16 56, Q1_0 4, Q2_0 20|IQ群/Q1_0/Q2_0が不可|不可|
|[Tsunderee Bonsai](https://huggingface.co/Tsunderee/Inkling-2-Mini-Bonsai-QAT-GGUF/tree/94f53ed83ad5366976e982b7633bfe2c64b51b3c) `94f53ed`|`bonsai_6g1-step60` 6,646,124,160 B (6.19 GiB)|F32 478, Q8_0 176, Q4_K 1, Q6_K 1, Q1_0 24, Q2_0 24|Q1_0/Q2_0が不可|不可|

同じ公開revisionには、Primeでは BF16〜Q8_0、drofnでは32K/48K/64K、dondonでは Q2_K_S/
Q2_K_XS/Q2_K_XXS/Q3_K、Bonsaiでは step60/step75 がある。今回実際にdirectoryを読んだのは表の
代表GGUFだけである。他のsiblingsについてはAPIの名前・サイズは確認済みだが、型互換性を推測しない。

## TensorFoldの受理経路

標準モデル用のGGUFローダーは `llama`、`mistral`、Qwen、Gemma 系だけを受理し
`inkling2_loop` を拒否する。ただしCLIのルーティングは Inkling を別の
`src/inkling2.zig` へ送るため、これだけを「Inkling非対応」の根拠にはしない。

Inkling専用ローダーは `inkling2_loop` と固定形状（48訪問、128 experts、top-k 8）を検証し、
必要なGGUF tensorを `packTensorToQk4_256`、`packTensorToQk3_128`、
`packTensorToQk4_128` でGPU向けに詰め替える。GGUF復号器の `canDequant()` が実装するのは
`F32`、`F16`、`BF16`、`Q4_0`、`Q4_1`、`Q5_0`、`Q5_1`、`Q8_0`、`Q4_K`、`Q5_K`、`Q6_K` のみで、
上表の `Q2_0`、IQ系、`MXFP4`、`NVFP4` は対象外である。したがって未対応型を含む専門家の
再パックは `UnsupportedGgmlType` で停止する。

48訪問は圧縮で省略してよい構造ではない。Inklingカーネルは `LOOP_MSG_COUNT=48` を持ち、
メタデータも `loop.count`、固定のblock/expert数および各訪問の注意パターンを検証する。量子化を
追加する場合も、48訪問・top-k 8・128 expertの順序、トークナイザ、K/VとShortConvの状態遷移を
変えず、同一logitsを比較する必要がある。

## 量子化形式の比較

|実装|確認した範囲|今回のInkling GGUFへの意味|
|---|---|---|
|TensorFold `vulkan_tf`|標準GGUFは Q4_K/Q5_K/Q6_K/Q8_0等をCPU側で復号しQK4へ再パック。Inklingも同じGGUF復号器を用いる。|`Q2_0`、IQ、MXFP4、NVFP4の実装が必要。|
|llama.cpp（PS5LM同梱 `d2bceda3d`）|ggml-vulkanに IQ1_S/IQ2_XXS/IQ2_XS/IQ2_S/IQ4_NLのget-rows pipelineがある。PS5LMはこのバックエンドでGGUFをGPUに置く。|TensorFoldの不足を埋める実装参照にはなるが、構造・ライセンスを確認して独自実装する。|
|PS5LM（`5e96235c`）|実行器は同梱llama.cpp。READMEは11.4 GB級の共有device heap、`docs/FLEET.md` は Inkling 9.1 GB（console weights 8,469 MiB）の実行記録を示す。|9.1 GBは「空き11.4 GBなら常に安全」ではない。KV、ワーク領域、UI/プロセス常駐分を別途計上する。|
|PS5_Vulkan|公開READMEでPS5向け Mesa/RADV Vulkan driver とされる。GGUF reader、量子化デコーダー、LLMカーネルはこのリポジトリの責務ではない。|Vulkan機能の土台であって、量子化互換性の証拠にはならない。TensorFoldまたはllama.cpp側で評価する。|

## 容量・変換・転送の見積り

### 転送後のディスク使用量

GGUFはバイト列のまま転送するため、完了後のモデルファイルは元サイズと同じである。安全な
`.part`→rename方式では、既存の同名完成品を残したまま再転送すると一時的に最大で旧ファイル+
新ファイルの約2倍の空き領域が要る。8.07 GiB、8.51 GiB、8.51 GiBの3本を同時に置く場合は
25.09 GiB（十進 26.94 GB）であり、キャッシュは別枠である。

Phase 6の候補容量（drofn 32K 7.32 GB、64K 6.62 GB、dondon Q2_K_S 7.99 GB、
Q2_K_XXS 6.48 GB、Bonsai QAT 6.19 GiB）は取得前の目安に留める。実ファイルの
GGUF header、分割有無、SHA-256、revision、全tensor型を同じ有界解析で確認してから選ぶ。

### TensorFoldの再パック容量

TensorFold QK4_256 は256要素を144 byteで保持するため、対象行列のGPU容量は
`rows × (cols / 256) × 144 byte`、すなわち約0.5625 byte/要素（4.5 bit/要素）である。
`.vktf` は4 KiB整列の永続QK4キャッシュで、初回ロード後にモデルディレクトリへ書かれる。
ヘッダ・entry・4 KiB丸めを除けば、再パックした行列の合計とほぼ同程度の追加ディスクを要する。
モデルGGUF、GPU上の再パック済み重み、`.vktf` は同じ8 GBとして扱ってはならない。

初回ロード中はGGUFの圧縮payload、行列ごとの復号/pack用host buffer、GPU upload、`.vktf` writer
stagingが重なる。コードはwriter stagingを16 GiBで打ち切るだけで、PS5のメモリ予算を保証しない。
QK4より低いビットのGGUFでも、対応外形式をF16/F32へ常駐展開すれば6〜8 GBという目的を失う。

Inkling用の実際の重み見積りは、単純な「GGUFサイズ×倍率」ではなく
`src/inkling2.zig:buildPackSpecs` の式で算定する。デフォルト語彙201,024、24 layer、hidden 2,304、
128 experts、FFN 1,152に対し、通常経路（`--tfq3`なし）は以下である。

```text
2 × QK4_256(vocab, hidden)
+ 24 × [QK4_256(QGRS_STRIDE, hidden)
        + QK4_256(KV_FUSED_ROWS, hidden)
        + QK4_256(hidden, Q_DIM)
        + QK4_256(128 × 2 × FFN, hidden)
        + QK4_128(128 × hidden, FFN)]
= 14,643,514,368 byte = 13.64 GiB
```

これは4候補すべてが同じ`inkling2_loop`固定形状であることをdirectoryから確認した範囲の、
**再パック済み大行列だけ**の値である。F32/F16小テンソル、256-byte alignment、KV cache、作業buffer、
`.vktf` header/entry/4 KiB alignmentは未加算なので、実使用量の下限として扱う。TFQ3を有効にする場合は
別形式・別精度の動作確認が必要で、ここから「PS5で収まる」とは導けない。

TFQ3 は safetensors等からのTensorFold独自変換経路であり、今回のGGUFのIQ/MXFP4/NVFP4を
直接実行する経路ではない。対応追加の最小経路は、各GGML block decoderを有界のchunk処理で実装し、
InklingのQK4/QK3パッカーに渡すことになる。直接GPU実行を選ぶなら、型ごとのblock layout、
SPIR-Vデコーダー、量子化型ディスパッチ、CPU参照との数値テストが別途必要である。

## PS5向け選定と次のゲート

1. 調べた4つの代表GGUFは未対応型を含む。各リポジトリの全形式が未対応とは限らない。Primeの対応形式と実機heap budgetを照合し、基本推論の候補を選ぶ。6〜8GB級モデルは低ビット経路の実装対象として継続する。
2. ローカル3本もそのゲートを通らない。PS5LM/llama.cppの比較対象としては保持できる。
3. 未対応型を追加するなら、実在3本と公開候補に共通する `Q2_0` とIQ系を優先する。ただしデコーダー
   追加だけでは13.64 GiB問題を解決しない。PS5向けには元の低ビット形式を直接GPUで使う、または
   常駐するexpertを限定する設計が必要であり、いずれも48訪問の数値等価性を守る必要がある。
4. 実装後はPCで、各block decoderの既知値、GGUF→GPU形式変換、48訪問のCPU参照logits、短い生成を
   確認してから、PS5のVulkanメモリ予算内でロードする。PS5の実機推論成功はこの文書では未確認である。

## 根拠

- TensorFold: `engines/vulkan_tf/src/gguf.zig`（GGML型・復号）、`src/inkling2.zig`
  （Inkling GGUF検証・再パック）、`src/kernels_inkling2.zig`（48訪問定数）、
  `src/pack_cache.zig`（`.vktf`）。
- PS5LM: `docs/FLEET.md`、`docs/ROADMAP.md`、`README.md` と同梱llama.cppの
  `ggml/src/ggml-vulkan/ggml-vulkan.cpp`。
- PS5_Vulkan: [mihawk-99/PS5_Vulkan README](https://github.com/mihawk-99/PS5_Vulkan/blob/main/README.md)。
- Phase 6/7: 指定された添付 `pasted-text-1.txt`。
- 公開候補: 各表のHugging Face revision固定tree URL、および同revisionのresolve URLに対する
  HTTP Range応答（`206`, `Content-Range: 0-16777215/全サイズ`）。
