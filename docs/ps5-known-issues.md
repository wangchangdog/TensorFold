# PS5 Linux検証の未解決事項

2026-12-02時点の記録。

## Ubuntu起動失敗: 復旧済み

2026-12-02、Payload Managerの自動読み込みにetaHENが含まれ、実行履歴にもあることを本体HTTP APIで確認した。ユーザー承認後、ユーザーが自動読み込みをオフにし、APIでfalseを確認。完全電源オフ後にetaHENを読み込んでいないことをユーザーが確認してから、同じLinuxローダーを1回送信した。

今回は `11.60 Linux wake chain armed` に到達し、レストモード復帰後にUbuntu 26.04.1 LTS / kernel 7.2.3へSSH接続できた。ローダー、カーネル、Mesaは変更していない。この条件で復旧したことは確認できたが、逆条件を再実行して因果を再現する試験はしていない。Linuxローダー上流はetaHEN/kstuffの併用を非対応としている。

[起動時の併用条件](https://github.com/ps5-linux/ps5-linux-loader)

以下は復旧前の経緯。

PS5 OSのIP `192.168.11.65` はpingに応答し、SSHは接続拒否。保存済みUbuntuのIPへのSSHはタイムアウトした。ユーザー提供ログとローカルの実行ログに `could not allocate bzimage` がある。

使用中ローダーのSHA-256は登録値と一致した。対応する公開版の `fetch_linux` では、ファイル検索の戻り値 `-1` を `size_t` に代入してから `< 0` を検査している。このためファイル未検出を見逃し、後続の `mmap` 失敗として表示し得る。今回のログにはファイル検出成功の通知がない。SSD未認識・ファイル未検出が調査候補であり、原因確定にはSSDの接続状態とファイルの確認が必要。

ユーザーが今回SSDが抜けていたことを確認した。ファイル未検出を示す状況と整合する。接続後はファイル検出に成功した。

SSD接続後のログでは `bzImage` と `initrd.img` の検出が成功した。後続の試行は `no free #SX stack page`、`REFUSED target page 0 ... before mutation`、`startup-AP carrier refused to arm (-2)` で停止している。最後の種類ではローダーがLinuxデータを準備済みと報告し、完全電源オフ後の再試行を要求した。

ユーザーが完全消灯してから電源を入れ直したことを確認後、既存ツールで1回送信した。SSDファイルの検出は成功したが `startup-AP carrier refused to arm (-2)` が再発した。単純な再起動不足という仮説では説明できない。追加送信は停止し、本体側で先に実行したpayload・起動アプリと版の確認を依頼した。その後の復旧結果は本節冒頭に記録した。

現行上流 `hv_defeat_1160.c` の `arm_startup_carrier` では、例外処理構造の整合性チェック失敗に `-2` を返す。使用中の旧リリースに対応する同ファイルの取得は404で失敗し、現行実装とバイナリの一致は未確認。現行コードだけから使用中バイナリの失敗原因を断定しない。

[現行上流のエラー条件](https://raw.githubusercontent.com/ps5-linux/ps5-linux-loader/main/source/hv_defeat_1160.c)

`could not allocate bzimage` はファイル準備中のエラーであり、これをハイパーバイザー処理の失敗と断定した初期説明は訂正する。2026-10-26の既存記録にも同じエラーがあり、その後の成功記録があるが、当時の原因を確定する証拠は残っていない。

[使用中リリースのファイル読み込み実装](https://raw.githubusercontent.com/soniciso1/ps5-linux-loader/v2026.10.22-all11-13/source/loader.c)

## 上流のメモリ・reasoning effort修正

Issue #5777と#5778は確認時点でopen。PR #5836もopenで、KV容量を要求分まで拡張する変更、割当診断、numeric/nested reasoning effort対応が提案されている。起点コミットには未反映。実機で未変更版を測定してから適用の必要性を判断する。

[上流PR #5836](https://github.com/ashhart/TensorFold/pull/5836)

CLIのInkling書式では、`--think`なしを文字列`none`としていた。一方、Bonsai固定revisionの`tokenizer.chat_template`はその選択肢を数値`0`へ変換する。上流確認head `da397fddfb615ad9d9cfa941a2ae87a35d909cec`でも未修正だったため、CLI側を`0`へ合わせた。期待文字列のRED/GREENと実機再生成で確認。日本語例は「ありがとう、今日はとても助かった。」となったが、2件ともthinking区間自体は残った。書式一致と「思考を完全に出さない」ことは区別し、後者の成功は主張しない。

## 低ビットモデル

未変更版のQK4全量化は約13.64 GiB必要だった。Q1/Q2のCPU復号、raw GPU expert演算、UMA host importを追加し、Bonsai step60の短い文章生成に成功した。全重み5.70 GiB、decode約21 tok/s。IQ系列など他形式の対応は含めない。

1024 tokensの一括Prefillでは`ring gfx_0.0.0 timeout`とRADV `SubmitFailed`が発生した。GPU負荷を停止し、後続の2048/4096を中止した。1送信32 tokensへ分割後、128〜4096の各条件と5,145-token文章の情報抽出に成功した。失敗ログも`benchmarks/raw/20261202-bonsai-context-1024/`へ保持した。

llama.cppの同一Bonsaiは128〜2048の測定に成功したが、既定ubatch 512の4KでGPUメモリ不足となった。プロセス終了後にdisplay-managerとgnome-shellの稼働、およびGPU演算テスト0 failuresを確認した。小さいバッチの比較は別条件として扱う。

## 検証済み範囲と残る制約

通常生成で8,543 / 16,703 / 32,343-token入力を処理し、各資料中央の指定ラベルを正答した。32KのPrefillは約12.5分。DFlash2/DSparkはgreedyの18比較で通常生成と出力一致、非ゼロ温度は各1件の動作確認まで。prefix cacheは563 tokensの再利用を確認した。Paged KVは512文脈の短文1件のみで、32KとDraft/prefix snapshotの同時利用は未検証。

Bonsaiは日本語system promptでthinkingを反復する例があり、同じ入力をllama.cppでも再現した。Tool Callingは宣言を受理しても構造化tool_callsを返せない例がある。reasoning_effort=noneの書式は整合させたが、thinking抑止の保証にはならない。APIを無条件に本番運用可能とはしない。

メモリは200msごとの観測で、全割当の厳密なピークや実行中のプロセス別Vulkan heap budgetではない。GPU温度・クロック・使用率・電力はこの環境では取得できなかった。OSページキャッシュを消しておらず、厳密なcold load比較は未実施。モデル全体のtoken ID/logits一致、広範な品質スコア、他のIQ/MXFP4/NVFP4モデルへの対応も残る。
