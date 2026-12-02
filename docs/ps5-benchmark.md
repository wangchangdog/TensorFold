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

短い品質確認では、英語の再実行が同じ本文、日本語の説明、`12 * 13`への`156`、Pythonの加算関数を確認しました。いずれもgreedy、max-context 512、max-tokens 64、exit 0です。これら4件を品質ベンチマーク全体の成績には一般化しません。llama.cppの同条件比較とlogits照合は未実施です。

結果: `benchmarks/results.json`、`benchmarks/results.csv`、対応する `benchmarks/raw/`。再現コマンド:

```sh
XDG_CACHE_HOME="$PWD/cache" BENCHMARK_EXTRA_ARGS='--device 0' \
  BENCHMARK_TIMEOUT_SECONDS=180 \
  sh scripts/benchmark-ps5-linux.sh models/qwen2.5-1.5b-instruct-q8_0.gguf
```

## 収集方法

PS5 上でビルド済みバイナリとローカルのモデルを指定します。既定で各 prompt 長（128, 512, 1024, 2048, 4096）を 3 回、128 token 生成で測ります。`model-bench` の synthetic token 入力を使うため、これはモデル品質や API の end-to-end 性能の代替ではありません。

```sh
VULKAN_TF_BIN=/path/to/vulkan_tf \
  scripts/benchmark-ps5-linux.sh /path/to/model.gguf
```

結果は `benchmarks/results.json`、`benchmarks/results.csv` と `benchmarks/raw/` に作成されます。失敗した試行も raw log と `incomplete` として残るので、失敗を削除して平均を良く見せないでください。`BENCHMARK_OUTPUT_DIR` で保存先、`BENCHMARK_PROMPT_LENS`、`BENCHMARK_REPS`、`BENCHMARK_TOKENS`、`BENCHMARK_WARMUP` で条件を固定できます。`BENCHMARK_EXTRA_ARGS` には `--dflash2 PATH`、`--dspark PATH`、`--no-wmma` などを一条件ずつ指定できます。

各 run は既存の `samples` を保持して追記します。各 sample 自身にモデル・バイナリの path と SHA-256、追加 argv、warmup、要求 token 数を持たせるため、異なる条件を混在させても上位 run metadata で誤帰属しません。更新時は排他 lock と atomic replace を使い、既存 JSON が破損していれば上書きせず失敗します。コマンド失敗または timeout は GPU hang/OOM の可能性があるため、後続セルを実行せず non-zero で終了します。一方、コマンドが 0 で終わったのに出力形式が欠けている場合は `incomplete` を保存して 0 で終了します。`timeout` が利用できる環境では既定 600 秒で停止させ、`BENCHMARK_TIMEOUT_SECONDS` で変更できます。`lavapipe` / `llvmpipe` と判明した renderer は `invalid_renderer` であり、GPU 実測ではありません。

`raw/*-system.txt` は実行前の DRM `mem_info_*` と、公開されている場合の `gpu_busy_percent` を記録します。これはサンプル間の snapshot であり、実行中のピークメモリ、温度、クロック、消費電力を証明しません。対応する hwmon/電力計測がない PS5 環境では、これらは明確に欠測です。

各比較行には、コミット、バイナリ、モデルと量子化、モデル revision、OS/Mesa/Vulkan、prompt 長、生成数、warmup、反復数、draft の有無、raw log を添えます。ドライバーや OS が異なる比較は「エンジンだけの差」と結論づけません。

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
