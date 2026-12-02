# PS5 Linux ベンチマーク手順

このページにはPS5 Linux上の実機演算テストと、今後のモデル測定手順を記録します。他機種の値や既存PS5LMの値を、この実機測定へ混在させません。

## 初回GPU演算テスト

2026-12-02、未変更エンジン `7d42a02b7e4a` の `vulkan_tf bench --device 0` をAMD GFX1013 / Mesa 26.0.8上で1回実行し、exit 0、0 failuresを確認しました。WMMA非対応の項目はスキップです。これはモデル推論速度ではありません。

| 演算 | 実測時間 | CPU参照との最大誤差 |
|---|---:|---:|
| FP16 GEMV 8192×8192 | 0.347 ms | 2.03e-6 |
| BF16 GEMV 8192×8192 | 0.349 ms | 2.86e-6 |
| QK4 GEMV 8192×8192 | 0.242 ms | 2.86e-6 |
| TFQ3 + FWHT-128 GEMV | 0.246 ms | 1.43e-6 |
| SIMD FP16 GEMM 2048³ | 8.902 ms | 7.63e-6 |
| GQA decode Wave32 | 0.044 ms | 1.30e-8 |

RMSNorm、SwiGLU、RoPE/KV/GQA、GDN、GPU ArgmaxもPASSでした。生ログ: `benchmarks/raw/20261202-ps5-kernel-bench.log`。モデルのPrefill/Decode、複数反復、llama.cpp比較は別途測定します。

## 小型Qwenモデルの実測

公式Qwen2.5-1.5B-Instruct Q8_0、revision `91cad51170dc346986eccefdc2dd33a9da36ead9`。モデルのSHA-256は `ps5-model-compatibility.md` と各sampleに記録しています。入力GGUFはQ8_0ですが、実行器は197 tensorsをQK4へ再パックし、warmロード時の重みは1,337.2 MiB、zero-copyは0 MiBでした。

同じAMD GPUで各入力長を3回、warmup 8、decode 128 tokens、draftなしで実行しました。以下は3回の算術平均で、全15回がexit 0、生成数128でした。`model-bench` は合成入力なので長文理解の品質テストとは区別します。

| 入力tokens | Prefill tok/s | Decode tok/s |
|---:|---:|---:|
| 128 | 561.03 | 157.60 |
| 512 | 550.17 | 138.77 |
| 1024 | 539.73 | 119.70 |
| 2048 | 519.53 | 93.80 |
| 4096 | 473.83 | 65.50 |

初回文章生成のloadは4,951 ms、同じ英文を新しいプロセスで再実行したloadは2,815 msでした。OSのファイルキャッシュを消しておらず、厳密なcold/warm比較ではありません。15試行は初回生成後のwarm条件です。重み以外のGPU使用量・システムRSSのピークは未測定です。

短い品質確認では、英語の再実行が同じ本文、日本語の説明、`12 * 13`への`156`、Pythonの加算関数を確認しました。いずれもgreedy、max-context 512、max-tokens 64、exit 0です。これら4件を品質ベンチマーク全体の成績には一般化しません。llama.cppの初回比較を下記に追記しました。logits照合は未実施です。

結果: `benchmarks/results.json`、`benchmarks/results.csv`、対応する `benchmarks/raw/`。再現コマンド:

```sh
XDG_CACHE_HOME="$PWD/cache" BENCHMARK_EXTRA_ARGS='--device 0' \
  BENCHMARK_TIMEOUT_SECONDS=180 \
  sh scripts/benchmark-ps5-linux.sh models/qwen2.5-1.5b-instruct-q8_0.gguf
```

## llama.cpp Vulkanの初回比較

公式Linux Vulkan x64成果物 b12921（commit `08dc1cea9e96f2f6fab5ba0dcb29d5f2b802090d`）を別ディレクトリへ配置し、SHA-256 `01c33467d15d21280b5e20663fe683f048a17b141cb0b8592c5c043313eb5b0f`を照合した。同じPS5、同じQwen GGUF、Vulkan0、全層GPU、Flash Attention有効、各3回。Decodeは`-d`で開始文脈深度を指定した。

| 文脈深度 | TensorFold Prefill | llama.cpp Prefill | TensorFold Decode | llama.cpp Decode |
|---:|---:|---:|---:|---:|
| 128 | 561.03 | 2121.06 | 157.60 | 180.11 |
| 512 | 550.17 | 2988.25 | 138.77 | 173.56 |
| 1024 | 539.73 | 2922.85 | 119.70 | 172.60 |
| 2048 | 519.53 | 2808.08 | 93.80 | 166.07 |
| 4096 | 473.83 | 2584.92 | 65.50 | 159.79 |

単位tok/s。TensorFoldの内部QK4とllama.cppのQ8_0で実行精度が異なる。合成入力やwarmupも同一ではなく、Decode深度測定中は別モデルのダウンロードが進行していたため、厳密な同条件A/Bとはしない。この測定条件ではllama.cppが高速だった。

同じuser-only ChatML本文のgreedy生成は両方正常終了したが、生成文は一致しなかった。TensorFoldは18 tokens、llama.cppは23 decode runsと報告。再量子化以外の差もあり得るため、logitsやtoken ID一致を確認済みとはしない。

```sh
llama-bench -m models/qwen2.5-1.5b-instruct-q8_0.gguf \
  -p 128,512,1024,2048,4096 -n 128 -r 3 -ngl 99 -dev Vulkan0 -fa on -o json
llama-bench -m models/qwen2.5-1.5b-instruct-q8_0.gguf \
  -p 0 -n 128 -d 128,512,1024,2048,4096 -r 3 -ngl 99 -dev Vulkan0 -fa on -o json
```

生値は`raw/20261202-llama-qwen*.json`、一覧は`llama-qwen-comparison.csv`。`results.json`のcomparisonsからも追跡できる。

## Q1/Q2 GPUカーネル検証

追加カーネルは実GPUでQ1/Q2ともPASS。H=2304、I=1152、2 rows、9 expertsからtop-k 8を選ぶ条件で、異なるroute ID・scale・ビット列を使った。binary64 CPU参照との最大絶対誤差はQ1のGU/downで1.63e-7/5.30e-8、Q2で3.73e-7/1.01e-7。既存GPUテストも失敗ゼロ。`raw/20261202-lowbit-kernel-test/`にログと200ms間隔のメモリ観測を保存した。

## Bonsai低ビットモデルの実測

実装commit `746294b`、バイナリSHA-256 `52ede52e19c0a8a997f2e27efa52505bae06045af062ac9c5d3886c53428ce24`。Bonsai step60の同一GGUFを使い、raw Q1/Q2 expertとQK4 dense tensor、実効Prefill chunk 32で測定した。まず既定chunkによる1024-token一括処理がring timeoutで失敗したため負荷を止め、分割後に以下を確認した。

| Prompt tokens | Prefill tok/s | Decode tok/s | 実生成数 |
|---:|---:|---:|---:|
| 128 | 48.7 | 21.3 | 128 |
| 512 | 48.4 | 21.0 | 128 |
| 1024 | 48.1 | 20.5 | 128 |
| 2048 | 47.6 | 20.4 | 128 |
| 4096 | 47.3 | 20.2 | 128 |

各条件は現時点で1回、warmupは同じpromptのPrefillと8 decode。全5条件exit 0。3反復の平均ではない。4K時のloadは4,078ms、Prefill 86,658.85ms、decode 6,343.64ms。全重み5,837.5 MiB、観測RSS/HWM最大5,562,314,752 bytes、最小MemAvailable 7,659,421,696 bytes、DRM GTT used最大6,259,281,920 bytesだった。

文章品質の別試験では、5,145-tokenの資料中の指定recordから`SAKURA-7392`を正しく抽出した（Prefill 47.0、decode 19.9 tok/s、exit 0）。数学は156、Python関数は`return a + b`。日本語は指定語を含んだが「お仕事にお疲れ」と不自然な表現があり、流暢性を合格扱いしない。入力・回答・判定は`benchmarks/bonsai-quality.json`と対応するraw directoryに保存した。これらの生成にはthinking区間も含まれる。

```sh
./vulkan_tf-lowbit-chunk32 model-bench models/bonsai_6g1-step60.gguf \
  --prompt-len 4096 --tokens 128 --warmup 8 --device 0
```

llama.cpp b12921では同一Bonsaiの128-token Prefillが223.83 tok/s、depth 0 decodeが41.27 tok/s（各3回）。512/1024/2048のPrefillは385.46/378.43/371.86 tok/sだった。一方、既定batch 2048 / ubatch 512の4096-token試験はGPU submissionのメモリ不足で終了した。後続測定を停止し、batch/ubatchを32にして4Kを再検証した。3回とも成功し、Prefill平均145.68 tok/s。depth 128/512/1024/2048/4096のDecode平均は41.91/41.42/40.76/40.59/40.24 tok/sだった。TensorFoldはdense tensorを再量子化し、chunkも異なるため、完全に同じ実行精度・バッチ条件の順位とはしない。

補足として、既存PS5LMの`ps5lm-benchmarks/results/performance.csv`（2026-12-01、run `dec01-inkling-2-mini-16384-q4_0`）は、Omko Q2_K・KV Q4_0・MTP offの短文でPrefill中央値55.72、Decode中央値26.65 tok/s（各3件）を記録している。これはPS5ネイティブOS、別GGUF、別KV形式、別入力の過去測定であり、今回のBonsai/Linuxとエンジンだけの速度差として比較しない。

## 収集方法

### DFlash2 / DSparkの3反復比較

同じBonsai、同じ数式・コードのprompt、greedy、context 512、最大192 tokens、device 0で、通常生成と各Draftを3回ずつ逐次実行した。計18回がexit 0で、thinkingを含む出力バイト列はすべて通常生成と一致した。

| 課題 | 実生成数 | 通常 tok/s | DFlash2 tok/s | 通常比 | DSpark tok/s | 通常比 |
|---|---:|---:|---:|---:|---:|---:|
| 12×13 | 48 | 20.80 | 23.70 | 1.139× | 26.70 | 1.284× |
| Python add関数 | 134 | 21.07 | 23.27 | 1.104× | 21.17 | 1.005× |

算術平均。生成数にはthinking/control tokenも含む。DFlash2の採用率は数学69.6%、コード86.5%、DSparkは90.2%、73.7%。エンジン報告のtokens/roundは順に4.90/3.46、4.08/2.65だった。短いHello例ではDFlash2が19.9 tok/sとなり、通常約21 tok/sより遅い。高速化は課題によって異なり、他GPUの報告値へ外挿しない。

[公式DFlash2](https://huggingface.co/incoai/Inkling-2-Mini-DFlash2)のrevisionは`4f9088ea66c21f2b99ed657d1941c306b03e84d2`、重み989,975,616 bytes。[公式DSpark](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/fcd43a4241eb71e9f56f5f4d4bb125438cc613d9/mtp.safetensors)はrevision `fcd43a4241eb71e9f56f5f4d4bb125438cc613d9`、635,801,416 bytes。各SHA-256を配布metadataと照合し、`benchmarks/draft-manifest.json`へ保存した。スクリプトなどの配布コードは実行していない。

全重みは通常5,837.5 MiBに対しDFlash2 6,244.8 MiB（+407.3）、DSpark 6,202.5 MiB（+365.0）。最初のDraft変換を含む観測RSS/HWMはそれぞれ6,743,576,576 / 6,364,745,728 bytes、最小MemAvailableは6,993,883,136 / 7,045,750,784 bytesだった。初回Draftロードは3,069 / 8,319ms、キャッシュを使ったprofile runでは324 / 698ms。これらはOS page cacheを制御したcold/warm比較ではない。

別のprofile runで先頭10ステップを計測した。DFlash2のcommit＋draft平均45.59ms、target verify平均159.54ms。DSparkは26.99 / 115.99msだった。commit＋draftには前回確定分の吸収処理が含まれ、純粋なDraft kernel時間ではない。profile runは上の速度平均へ含めない。

```sh
python3 run_ps5_speculation.py --binary ./vulkan_tf-api-validation \
  --model models/bonsai_6g1-step60.gguf --dflash2 models/dflash2 \
  --dspark models/dspark/mtp.safetensors --sampler measure-ps5-run.py \
  --output speculation-comparison-new --reps 3
```

集計は`benchmarks/bonsai-speculation.json`とCSV、全runは`benchmarks/raw/20261202-speculation-comparison/`。非ゼロ温度の完全一致は要求せず、既存のrejection samplingの単体テストと別の実機動作確認で扱う。

### API

APIの応答・入力検査・SSE・キャンセル・prefix再利用と、回答品質の制限は[API手順と結果](ps5-api.md)に記録した。

PS5 上でビルド済みバイナリとローカルのモデルを指定します。既定で各 prompt 長（128, 512, 1024, 2048, 4096）を 3 回、128 token 生成で測ります。`model-bench` の synthetic token 入力を使うため、これはモデル品質や API の end-to-end 性能の代替ではありません。

```sh
VULKAN_TF_BIN=/path/to/vulkan_tf \
  scripts/benchmark-ps5-linux.sh /path/to/model.gguf
```

結果は `benchmarks/results.json`、`benchmarks/results.csv` と `benchmarks/raw/` に作成されます。失敗した試行も raw log と `incomplete` として残るので、失敗を削除して平均を良く見せないでください。`BENCHMARK_OUTPUT_DIR` で保存先、`BENCHMARK_PROMPT_LENS`、`BENCHMARK_REPS`、`BENCHMARK_TOKENS`、`BENCHMARK_WARMUP` で条件を固定できます。`BENCHMARK_EXTRA_ARGS` には `--dflash2 PATH`、`--dspark PATH`、`--no-wmma` などを一条件ずつ指定できます。

各 run は既存の `samples` を保持して追記します。各 sample 自身にモデル・バイナリの path と SHA-256、追加 argv、warmup、要求 token 数を持たせるため、異なる条件を混在させても上位 run metadata で誤帰属しません。更新時は排他 lock と atomic replace を使い、既存 JSON が破損していれば上書きせず失敗します。コマンド失敗または timeout は GPU hang/OOM の可能性があるため、後続セルを実行せず non-zero で終了します。一方、コマンドが 0 で終わったのに出力形式が欠けている場合は `incomplete` を保存して 0 で終了します。`timeout` が利用できる環境では既定 600 秒で停止させ、`BENCHMARK_TIMEOUT_SECONDS` で変更できます。`lavapipe` / `llvmpipe` と判明した renderer は `invalid_renderer` であり、GPU 実測ではありません。

`raw/*-system.txt` は実行前の DRM `mem_info_*` と、公開されている場合の `gpu_busy_percent` を記録します。これはサンプル間の snapshot であり、実行中のピークメモリ、温度、クロック、消費電力を証明しません。対応する hwmon/電力計測がない PS5 環境では、これらは明確に欠測です。

各比較行には、コミット、バイナリ、モデルと量子化、モデル revision、OS/Mesa/Vulkan、prompt 長、生成数、warmup、反復数、draft の有無、raw log を添えます。ドライバーや OS が異なる比較は「エンジンだけの差」と結論づけません。

`scripts/measure-ps5-run.py --output NEW_DIR --timeout 300 -- COMMAND ...`はstdout/stderr、200ms間隔のプロセスRSS/HWM、MemAvailable、DRMメモリを保存する。既存出力先を上書きしない。時間制限またはMemAvailableが512 MiB未満で子プロセス群を停止し、理由をsummaryへ記録する。観測したHWMは全期間の厳密なpeakを保証せず、DRM値はシステム全体であり、Vulkanのプロセス別heap usageとは異なる。

## 比較の扱い

主比較は、同じ PS5 Linux・同じ GGUF・同じ tokenizer/chat template・同じ context・同じ生成数・同じサンプリング・同じ同時実行数で測った llama.cpp Vulkan です。TensorFold の `model-bench` は llama.cpp 側の同等な prefill/decode 測定と条件を合わせ、API の比較では両者を loopback API で起動し、同じ request body を使います。

`LLAMA_CPP_BENCH_BIN` と `LLAMA_CPP_MODEL` を両方設定すると、同じ prompt 長・生成数・反復数で `llama-bench -m MODEL -p LEN -n TOKENS -r REPS -o json` を実行し、raw log と `results.json` の `comparisons` に保存します。llama.cpp の JSON schema は TensorFold の `model-bench` と同一ではないため、数値を推測して混在させません。比較表は各 raw log の実際の測定項目・モデル・量子化・renderer を確認してから作成します。

既存 PS5LM の実測は補足列として保存します。PS5LM は PS5 ネイティブ環境での別ランタイムであり、PS5 Linux/Vulkan/llama.cpp との直接順位比較には使いません。公開済みの Strix Halo 値（例: 59 tok/s や DFlash2 の 104.4 tok/s）も参考値であって PS5 の予測値ではありません。

## API の安全な起動

最初は loopback にのみ bind します。次の wrapper は host を受け付けず、常に `127.0.0.1` を指定します。

```sh
VULKAN_TF_BIN=/path/to/vulkan_tf \
  scripts/serve-ps5-linux.sh /path/to/model.gguf 8080 -- --max-context 4096

curl http://127.0.0.1:8080/v1/models
curl http://127.0.0.1:8080/health
```

開発 PC から試す必要がある場合も、既存の SSH local forwarding を使用し、`0.0.0.0` bind、ルーター設定、外部公開は行いません。`/v1/chat/completions` は greedy の短い要求、SSE、system prompt、多ターン、異常入力を順に確認し、各 request/response を秘密情報を除いて raw 記録に残します。

## 受け入れ条件

- 通常生成は 512、1024、2048、4096 context を段階的に確認する。
- DFlash2 と DSpark は通常生成が安定してから別々に測り、acceptance rate、tok/round、追加メモリ、greedy 出力一致を記録する。
- GPU/システムメモリは load、prefill、decode、KV 拡張の各段階を区別する。`raw/*-system.txt` は開始時の補助情報であり、ピークの代替ではない。
- 値が未取得なら「未測定」と記載し、他環境の値から補完しない。

## センサーの取得限界

この実機のcard0で`gpu_busy_percent`、`pp_dpm_sclk`、`pp_dpm_mclk`、hwmonの`temp1_input`/`power1_average`を確認したが、読み取り可能な値はなかった。GPU使用率、動作クロック、温度、消費電力の数値は未取得で、速度から推定しない。OS設定変更や追加driver導入は行っていない。
