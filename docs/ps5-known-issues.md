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

ユーザーが完全消灯してから電源を入れ直したことを確認後、既存ツールで1回送信した。SSDファイルの検出は成功したが `startup-AP carrier refused to arm (-2)` が再発した。単純な再起動不足という仮説では説明できない。追加送信は停止し、本体側で先に実行したpayload・起動アプリと版の確認を依頼中。

現行上流 `hv_defeat_1160.c` の `arm_startup_carrier` では、例外処理構造の整合性チェック失敗に `-2` を返す。使用中の旧リリースに対応する同ファイルの取得は404で失敗し、現行実装とバイナリの一致は未確認。現行コードだけから使用中バイナリの失敗原因を断定しない。

[現行上流のエラー条件](https://raw.githubusercontent.com/ps5-linux/ps5-linux-loader/main/source/hv_defeat_1160.c)

`could not allocate bzimage` はファイル準備中のエラーであり、これをハイパーバイザー処理の失敗と断定した初期説明は訂正する。2026-10-26の既存記録にも同じエラーがあり、その後の成功記録があるが、当時の原因を確定する証拠は残っていない。

[使用中リリースのファイル読み込み実装](https://raw.githubusercontent.com/soniciso1/ps5-linux-loader/v2026.10.22-all11-13/source/loader.c)

## 上流のメモリ・reasoning effort修正

Issue #5777と#5778は確認時点でopen。PR #5836もopenで、KV容量を要求分まで拡張する変更、割当診断、numeric/nested reasoning effort対応が提案されている。起点コミットには未反映。実機で未変更版を測定してから適用の必要性を判断する。

[上流PR #5836](https://github.com/ashhart/TensorFold/pull/5836)

## 低ビットモデル

調べた6〜8GB級GGUFには未対応の量子化型があり、現在のQK4への再パックでは重量行列だけで約13.64 GiBと見積もられる。初期実機device-local heap budgetは約4.89 GiBだった。型のデコードだけでなく、低ビット重みを保持してGPU実行する経路が主要課題になる。詳細は `ps5-model-compatibility.md` に記録した。

## 残る実機検証

実GPU Computeの `bench --device 0` は0 failuresで成功し、小型Qwen2.5-1.5Bの短いgreedy生成も正常終了した。Inkling、長文での品質・安定性、メモリピーク、llama.cpp比較、DFlash2/DSpark、API機能は未完了。モデルベンチマークの実測件数は `benchmarks/results.json` を参照する。
