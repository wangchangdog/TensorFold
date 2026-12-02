# PS5 Linux向けビルド

2026-12-02に上流 `7d42a02b7e4a89bb0c8619c97e0444767fc799b5` を取得し、`feature/ps5-linux-vulkan` を作成した。初回は未変更版を検証し、その後にQ1/Q2低ビット経路を追加した。

## ビルド結果

Apple Silicon MacでZig 0.17.0を使い、Linux x86-64向け実行ファイルと共有ライブラリの6ビルドステップが成功した。Zig配布アーカイブのSHA-256を公式値 `b607e9b9234790a008116ae5bdb71c6243b84b9fb42a53a9e70fde41c06c536a` と照合した。

```sh
ZIG=/path/to/zig-0.17.0/zig scripts/build-ps5-linux.sh
```

出力は `engines/vulkan_tf/zig-out/bin/vulkan_tf` と `engines/vulkan_tf/zig-out/lib/libvulkantf.so`。実行ファイルはLinux x86-64 ELF、動的ローダーは `/lib64/ld-linux-x86-64.so.2`、確認した最大要求glibcシンボル版は2.28だった。PS5のglibc 2.43で起動・実GPU演算を確認した。

初回の実行ファイルSHA-256は `7f4efa45d6f5326ceef89557c8ca21d39c60ae6b3ce97a681cbb21b80d760589`、共有ライブラリは `7290be5fb917bad2936797747aa9bbfdeb941759f5ffd0d9ae9574c02313d21a`。

低ビットQ1/Q2と32-token Prefill分割を追加した版もLinux x86-64の6/6ステップが成功した。実機候補`vulkan_tf-lowbit-chunk32`のSHA-256は`52ede52e19c0a8a997f2e27efa52505bae06045af062ac9c5d3886c53428ce24`。初回成功版を上書きせず、専用run内の別名で配置している。

## ホストでの確認

- Python `tests/test_suite.py --unit-only` は成功。
- 既存amd64 Linuxコンテナで `--version`、`--help`、`info` が成功。認識したデバイスはllvmpipeであり、このコンテナ試験はPS5実GPUの検証ではない。
- Macでの初回 `zig build test` は180成功、1スキップ、5失敗。5件はいずれもGGUF fixtureのファイル作成で失敗。`XDG_CACHE_HOME` を作業ディレクトリ内へ指定した再実行は185成功、1スキップ、0失敗。
- Linux x86-64 DebugテストはQEMUでSIGSEGV。ネイティブARM64 LinuxのDebug版と、QEMU上のx86-64 ReleaseSafe版はともに185成功、1スキップ、0失敗。SIGSEGV後に残ったDebugテスト専用コンテナは停止した。

## 実機への配置

追加実装後のMacホストテストは188成功、1スキップ、0失敗。Python unit-onlyも成功し、メモリ計測器の終了コード保持、timeout、出力先保護、proc単位変換に加え、SIGTERM時の子プロセス回収を含む5テストも成功した。

Linux起動後、信頼済みSSH設定とホスト別名を指定する。

```sh
scripts/deploy-ps5-linux.sh /path/to/ssh_config ps5-linux-coro
```

スクリプトはLinux x86-64を確認し、ユーザーのホームに新しい `tensorfold-runs/run-*` を作成する。転送後にSHA-256と `--version` を確認する。設定した接続先がPS5 OSのIPかUbuntuのIPかは、SSHのホスト鍵と `uname` で確認する。

## 実機での初回検証

2026-12-02に `~/tensorfold-runs/run-273IyOuf` へ配置し、全5ファイルのSHA-256照合と `--version` が成功した。未変更版で `info --device 0` と `bench --device 0` を実行し、AMD GFX1013を選択、演算比較は0 failuresで完了した。WMMA非対応の項目はスキップされ、SIMD経路が成功した。詳細は `ps5-benchmark.md`。

## 最終検証への参照

環境プローブ、小型Qwenとllama.cppの初回比較、Q1/Q2 GPU数値照合、Bonsaiの短い生成は完了した。低ビット版の4Kから32Kの入力、同モデル比較、DFlash2/DSpark、APIの実機試験まで完了した。最新の達成範囲は`ps5-benchmark.md`と`ps5-known-issues.md`を参照。

APIの空messages拒否を含むcommit `5c26d6c`の実行ファイルは`60520ffaf91c323ebd6bb95c4a7c70b84b8b4de0596cb8e9ac85703d45f4ff6d`。ホスト188成功/1スキップ、クロスビルド6/6成功、実機APIで不正JSON・空配列・型違反の400を確認した。
