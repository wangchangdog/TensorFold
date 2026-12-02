# PS5 Linux / TensorFold 実機検証結果

2026-12-02。Ubuntuの起動を復旧し、PS5実GPUでTensorFold、6.19 GiBのBonsai QAT、32K入力、DFlash2/DSpark、ループバックAPIを検証した。主要な動作目標を達成したが、llama.cppより高速という結果ではなく、日本語・Tool Callingには制約が残る。

## 実装と環境

- 作業branch: `feature/ps5-linux-vulkan`。起点は`7d42a02b7e4a89bb0c8619c97e0444767fc799b5`。
- Ubuntu 26.04.1 LTS、kernel 7.2.3、Mesa/RADV 26.0.8、AMD GFX1013（1002:13db）。device 0を指定した。llvmpipeの値はGPU実測に含めない。
- `gguf.zig`、`dspark.zig`にQ1_0/Q2_0 CPU復号を追加。`kernels_inkling2.zig`と`inkling2.zig`にraw expert演算、量子化形式のdispatch、UMA host importを追加した。
- 48訪問のモデル構造を保持し、expertのQK4全量化を避けた。全重みは約13.64 GiBの見積りから実測5.70 GiBへ収まった。dense tensorは既存QK4経路を使う。
- raw Prefillを32 tokens単位に分割し、実機で発生した長いGPU submissionのtimeoutに対処した。
- CLIのthinking effortを書式上の数値0へ整合させ、APIの空messagesを400で拒否した。
- ローダー、OS、カーネル、Mesa、SSH認証設定、既存モデル・PS5LMを変更していない。Payload Managerの自動読み込みはユーザー操作でオフになっている。

## 実測結果

モデルは`Tsunderee/Inkling-2-Mini-Bonsai-QAT-GGUF`の`bonsai_6g1-step60.gguf`、revision `94f53ed83ad5366976e982b7633bfe2c64b51b3c`。ファイル6,646,124,160 bytes、全重み6,121,021,440 bytes。詳細なSHA-256、型構成、他候補の調査は[モデル互換性](ps5-model-compatibility.md)に記録した。

| 条件 | 結果 |
|---|---|
| 小型Qwen2.5-1.5B | 文章生成・128〜4096入力の各3反復成功 |
| Bonsai通常生成 | 128〜4096入力の各3反復、計15試行成功、各128 tokens生成 |
| Bonsai 4K平均 | Prefill 47.23 tok/s、Decode 20.27 tok/s |
| 同一Bonsaiのllama.cpp | batch/ubatch 32で4K Prefill 145.68 tok/s、depth 4096 Decode 40.24 tok/s、各3回 |
| 8K / 16K / 32K | 入力8,543 / 16,703 / 32,343 tokensの情報抽出を各1件正答 |
| 32K性能 | Prefill 43.0 tok/s、入力処理751.3秒、Decode 19.0 tok/s |
| DFlash2 | 数学1.139倍、コード1.104倍（各3回） |
| DSpark | 数学1.284倍、コード1.005倍（各3回） |
| Draftの出力一致 | 数学・コード、通常/DFlash2/DSpark計18試行で全文一致 |
| Paged KV | 512文脈の短文1件で成功、通常KVと出力一致 |

llama.cppとは入力GGUFが同じでもdense量子化、合成入力、warmup等が異なる。エンジンだけの厳密なA/Bとはしない。PS5LMの過去測定は別OS・別モデルなので補足値として分離した。32Kの正答は1件の情報抽出で、広い品質保証ではない。

32Kのサンプル観測ではRSS/HWM最大5,620,256,768 bytes、最小MemAvailable 6,895,108,096 bytes、DRM GTT used最大7,054,086,144 bytes、VRAM used最大493,580,288 bytes、プロセスVmSwap 0。GTT totalは7,568,859,136 bytesであり、32KとDraft・多数prefix snapshotの併用余裕は保証しない。200ms間隔の観測を厳密なVulkan割当ピークとは呼ばない。

## APIと残る制約

`/health`、`/v1/models`、会話、多ターン、SSE、切断によるキャンセル、不正入力400を確認した。prefix 563 tokens再利用でPrefillが12,119msから439msへ短縮し、出力は一致した。Hello例のTTFTは0.518秒。

日本語system指示の反復はllama.cppでも再現した。Tool Callingは生成上限を192から512へ増やしても構造化tool_callsを返せなかった。reasoning_effort=noneでもthinkingは残る。APIの自動起動は設定せず、試験サーバーは終了した。

温度・クロック・GPU使用率・電力は読めるセンサーがなく未取得。厳密なcold load、モデル全体のtoken ID/logits一致、32K+Draft、長文Paged KV、他のIQ/MXFP4/NVFP4形式は未検証または未実装。次の改善はraw Prefillの行間重み共有とタイル化GEMM、raw/dense cacheの分離、品質差のlogit照合が候補となる。

## 再現と検証

ビルドはMacでZig 0.17.0を使う。

```sh
ZIG=/path/to/zig-0.17.0/zig scripts/build-ps5-linux.sh
```

現在のPS5上では専用ディレクトリの検証済みバイナリを使える。

```sh
cd ~/tensorfold-runs/run-273IyOuf
./vulkan_tf-api-validation generate models/bonsai_6g1-step60.gguf \
  --prompt 'What is 12 multiplied by 13?' --max-tokens 128 \
  --max-context 1024 --temp 0 --device 0
```

- ホストテスト188成功・1スキップ。クロスビルド6/6成功。Python unit-only成功。
- 実GPUの既存演算と追加Q1/Q2のCPU参照比較は0 failures。Qwenの生成回帰も一致した。
- 有界メモリ計測器の5テスト成功。timeout・SIGTERM時の子プロセス回収を含む。
- JSON/CSVの全30通常推論sampleとraw参照を照合した。追加runnerは実機実行と構文検査で確認した。
- 最終確認でdisplay-manager/gnome-shellは稼働し、検証用推論プロセスは残っていない。MemAvailableは14,092,177,408 bytesへ戻り、GTT/VRAMも最終API試験の開始値へ戻った。10:40 UTC以降のkernel journalは記録なし。証拠は`benchmarks/raw/20261202-final-health.log`。

## 成果物とコミット

- [全測定と再現手順](ps5-benchmark.md)、[APIの起動手順](ps5-api.md)、[メモリ分析](ps5-memory-analysis.md)、[残る制約](ps5-known-issues.md)。
- `scripts/`にbuild/deploy/probe/benchmark/serveと有界メモリ計測器。`benchmarks/`にJSON/CSV、検証スクリプト、成功・失敗双方のrawログ。
- `746294b`: raw Q1/Q2 GPU・UMA対応。`4a95d5f`: メモリ計測・ADR。`e3ddede`: CLI effort整合。`5c26d6c`: API入力検査。`33d38d5`: 検証プロセスの中断時回収。調査・実測記録も別コミットへ保存。
- CPU復号の実装担当はgpt-5.6-terra / medium、昇格・fallbackなし。GPU・統合・実機検証は主担当が実施した。
- Skillの振り返りは読み取りのみ。逐次実機操作・有界停止は既存手順で扱えたため、Skillへの重複追記は行っていない。

ローカルコミットのみで、push・PR作成・外部公開は行っていない。
