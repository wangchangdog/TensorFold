# Bonsai Q1/Q2のPrefill・Decode高速化

2026-12-02、PS5 LinuxのAMD GFX1013で、Bonsai step60のexpertカーネルだけを変更して比較した。全重みは両版とも6,121,021,440 bytes。低ビットの形式、計算精度、加算順、ルーティングと訪問順は同一である。

## 原因と変更

旧版はGPUの各laneが32要素間隔で1要素ずつ処理した。Q1の128要素またはQ2の64要素が同じFP16スケールを共有するため、同じlaneがブロックの位置計算とスケール読み込みを4回または2回繰り返した。Prefillでは入力行ごと、Decodeでは生成トークンごとにこのコストがかかった。

新版は18-byteブロック単位にループし、同じlaneが処理する2個または4個の重みについてスケールと先頭位置を再利用する。内側の演算をコンパイル時に展開し、gate/up投影とdown投影の両方に適用した。数値参照試験は実形状 H=2304、I=1152、top-k 8で実行した。

## GPUタイムスタンプ

通常速度とは別にプロファイラーを有効にして計測した。表は48訪問中の同じ訪問（v1）のgate/upとdownを合わせた時間である。

| 処理 | 旧版 | 新版 | 訪問全体（旧 → 新） |
|---|---:|---:|---:|
| Decode（1行、位置15） | 412 µs | 191 µs | 551 → 330 µs |
| Prefill（4行、位置32） | 1,484 µs | 697 µs | 1,737 → 953 µs |

別の3訪問でも両演算の時間が短縮した。全48訪問のGPU時間はDecodeで27.95 → 18.65 ms、4行Prefillで90.24 → 56.02 ms。4行の値は36-token入力の最後のchunkの値である。これでTensorFold側の遅延の一因を特定できた。llama.cppとの差には、各実装のdense重み形式、バッチ処理、残りのGPU演算も含まれる。

## 実行環境

同じPS5（device 0）、Ubuntu 26.04.1、kernel 7.2.3、RADV 26.0.8。Bonsai GGUFのSHA-256は `9032fe8fd4583c1d47dc0a5aada1d3c5b4ffc74f0d3b99d0db4016c9bca1e70d`。TensorFoldは32-token Prefill chunk、llama.cpp b12921はVulkan0、全層GPU、batch/ubatch 32。計時値からモデルのロードを除く。

| PS5上の実行ファイル | SHA-256 |
|---|---|
| vulkan_tf-api-validation（旧版） | 60520ffaf91c323ebd6bb95c4a7c70b84b8b4de0596cb8e9ac85703d45f4ff6d |
| perf-block-v1/vulkan_tf-block（新版） | a5c335ec33d351f27c25fa14ed90bd78ff52432fbefc6e39321bfa02b07c8e2b |
| llama-completion | 7119bef261611b26f326f7c4da4dc3fdeb7bb28e2faf1ec392bda7b21215ef52 |

## 4Kでの新旧比較

同じ実機の `model-bench` で合成入力、同じpromptを使うwarmupと8 decode、計時区間の128 decodeを指定した。今回の各1回の測定で、4,096-token Prefillは86.70秒から52.38秒へ、続く128-token Decodeは6.31秒から5.11秒へ短縮した。最終token IDは両版とも220だった。

| 入力長 | 旧Prefill | 新Prefill | 旧Decode | 新Decode |
|---:|---:|---:|---:|---:|
| 128 | 48.7 | 82.0 | 21.3 | 26.5 |
| 4096 | 47.2 | 78.2 | 20.3 | 25.1 |

単位はtok/s。CPU参照との最大絶対誤差はQ1で1.63e-7、Q2で3.73e-7。実GPUの演算試験は失敗0件、ホストテストは188成功・1スキップだった。

## 同一文章での3実装比較

各プロセスに同一GGUFと、事前にInkling書式にした同一文章を渡した。3実装がいずれも入力191 tokens、生成128 tokens、Decodeの分母127ステップを報告した。文脈512、temperature 0、投機的生成なし、1リクエスト。各実装を1番目・2番目・3番目に1回ずつ配置し、3試行の算術平均を取った。

| 実装 | Prefill tok/s | Decode tok/s |
|---|---:|---:|
| TensorFold旧版 | 48.50 | 21.17 |
| TensorFold新版 | 81.73 | 26.33 |
| llama.cpp b12921 | 124.35 | 40.60 |

TensorFoldはPrefillが68.5%、Decodeが24.4%向上した。新版とllama.cppの速度比はそれぞれ0.66倍と0.65倍。TensorFold新旧の生成結果はthinkingと制御トークンを含め全バイト一致した。llama.cppも同じgreedy条件で自由生成した。各エンジンの内部重み形式とタイマー境界は実装に従う。

生データは [9試行のJSON](../benchmarks/raw/20261202-lowbit-perf/matched/results.json) と [GPUプロファイル・4Kログ](../benchmarks/raw/20261202-lowbit-perf/) にある。PS5の専用runディレクトリで次のコマンドを実行すると、同じバイナリとモデルで比較できる。

```sh
cd ~/tensorfold-runs/run-273IyOuf
python3 perf-block-v1/run_ps5_same_input_compare.py \
  --base-binary ./vulkan_tf-api-validation \
  --candidate-binary ./perf-block-v1/vulkan_tf-block \
  --tensorfold-model models/bonsai_6g1-step60.gguf \
  --llama-model models/bonsai_6g1-step60.gguf \
  --llama-binary ./llama-b12921/llama-b12921/llama-completion \
  --sampler measure-ps5-run.py --tokens 128 --output perf-block-v1/repeat-new
```
