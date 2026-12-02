# PS5 Linux向けビルド

2026-12-02に上流 `7d42a02b7e4a89bb0c8619c97e0444767fc799b5` を取得し、`feature/ps5-linux-vulkan` を作成した。エンジンのソースは未変更である。

## ビルド結果

Apple Silicon MacでZig 0.17.0を使い、Linux x86-64向け実行ファイルと共有ライブラリの6ビルドステップが成功した。Zig配布アーカイブのSHA-256を公式値 `b607e9b9234790a008116ae5bdb71c6243b84b9fb42a53a9e70fde41c06c536a` と照合した。

```sh
ZIG=/path/to/zig-0.17.0/zig scripts/build-ps5-linux.sh
```

出力は `engines/vulkan_tf/zig-out/bin/vulkan_tf` と `engines/vulkan_tf/zig-out/lib/libvulkantf.so`。実行ファイルはLinux x86-64 ELF、動的ローダーは `/lib64/ld-linux-x86-64.so.2`、確認した最大要求glibcシンボル版は2.28だった。PS5のglibc 2.43で起動・実GPU演算を確認した。

今回の実行ファイルSHA-256は `7f4efa45d6f5326ceef89557c8ca21d39c60ae6b3ce97a681cbb21b80d760589`、共有ライブラリは `7290be5fb917bad2936797747aa9bbfdeb941759f5ffd0d9ae9574c02313d21a`。

## ホストでの確認

- Python `tests/test_suite.py --unit-only` は成功。
- 既存amd64 Linuxコンテナで `--version`、`--help`、`info` が成功。認識したデバイスはllvmpipeであり、PS5実GPUの検証は未実施。
- Macでの初回 `zig build test` は180成功、1スキップ、5失敗。5件はいずれもGGUF fixtureのファイル作成で失敗。`XDG_CACHE_HOME` を作業ディレクトリ内へ指定した再実行は185成功、1スキップ、0失敗。
- Linux x86-64 DebugテストはQEMUでSIGSEGV。ネイティブARM64 LinuxのDebug版と、QEMU上のx86-64 ReleaseSafe版はともに185成功、1スキップ、0失敗。SIGSEGV後に残ったDebugテスト専用コンテナは停止した。

## 実機への配置

Linux起動後、信頼済みSSH設定とホスト別名を指定する。

```sh
scripts/deploy-ps5-linux.sh /path/to/ssh_config ps5-linux-coro
```

スクリプトはLinux x86-64を確認し、ユーザーのホームに新しい `tensorfold-runs/run-*` を作成する。転送後にSHA-256と `--version` を確認する。設定した接続先がPS5 OSのIPかUbuntuのIPかは、SSHのホスト鍵と `uname` で確認する。

## 実機での初回検証

2026-12-02に `~/tensorfold-runs/run-273IyOuf` へ配置し、全5ファイルのSHA-256照合と `--version` が成功した。未変更版で `info --device 0` と `bench --device 0` を実行し、AMD GFX1013を選択、演算比較は0 failuresで完了した。WMMA非対応の項目はスキップされ、SIMD経路が成功した。詳細は `ps5-benchmark.md`。

## 再開点

環境プローブ、`info`、`bench`、小型Qwenの生成と4Kまでの合成入力測定は実機で完了した。次はllama.cppとの比較、低ビットInklingの実装・検証へ進む。小型モデルの成功をInklingの互換性や品質と混同しない。
