# PS5 LinuxのOpenAI互換API

2026-12-02、commit `5c26d6c`のBonsai Q1/Q2版を実GPUで検証した。専用runの`vulkan_tf-api-validation`を使い、127.0.0.1:8080だけで待ち受けた。各試験後に専用プロセスを停止した。自動起動は設定していない。

## 確認結果

| 項目 | 実測結果 |
|---|---|
| `/health`、`/v1/models` | 200、AMD GFX1013・Inkling・実際のcontext上限を返す |
| 通常チャット | 12×13に156、再要求も全文一致 |
| 会話の継続 | 前回答に1を加える質問へ157 |
| SSE | reasoning/content、usage、`[DONE]`を受信 |
| 最初のtokenまでの時間 | Hello例で0.518秒、全応答3.249秒。thinkingを含む60 tokens |
| キャンセル | 最初のtokenで切断後、サーバーログは4 tokensで停止。次のhealthは200 |
| 不正入力 | 不正JSON、空messages、messages型違反、message型違反を400で拒否 |
| Prefix Cache | 581-token入力の2回目で563 tokensを再利用。Prefill 12,119ms→439ms、回答全文一致 |
| System Prompt | 日本語指定で日本語を返す例はあるが「友だ、ありがとう。」など不自然さが残る |
| Reasoning Effort | `none`は数値0へ変換されるが、Bonsaiはthinkingを出力した。完全抑止は未達 |
| Tool Calling | 宣言を受け付けるが、今回の例では構造化tool_callsを返さず、192/512-token上限へ達した |

APIが200を返したことと、モデルの回答品質は別に判定する。日本語system promptを繰り返して最終回答が空のまま上限へ達する例も保存した。Tool Callingの成功は主張しない。検証用add関数は実行していない。

初期版は空messagesから生成を始めたため、既存の配列型検査の直後に空配列の400応答を追加した。修正前後の生ログはそれぞれ`benchmarks/raw/20261202-api-check-effort0/`、`20261202-api-check-validated/`。

## キャッシュの条件

Inklingのsnapshot保存下限は512 tokens。短い入力は保存対象外で、snapshotと入力が完全に同じ長さの場合も現行のbestMatch対象外となる。長いsystem prefixと短いuser質問に分けた試験では、system部分を再利用できた。証拠は`benchmarks/raw/20261202-api-prefix-confirmation/`と`20261202-api-server-prefix/`。

## 起動と再検証

PS5へ既存SSH設定で接続し、専用runディレクトリで実行する。

```sh
cd ~/tensorfold-runs/run-273IyOuf
VULKAN_TF_BIN="$PWD/vulkan_tf-api-validation" \
  sh scripts/serve-ps5-linux.sh models/bonsai_6g1-step60.gguf 8080 \
  -- --max-context 1024 --device 0
```

別のSSHセッションから実行する。出力先は未作成のディレクトリを指定する。

```sh
cd ~/tensorfold-runs/run-273IyOuf
python3 check_ps5_api.py --port 8080 --output api-check-new --extended
```

この実機の既存SSH設定ではport forwardingが許可されていないため、実機上のPython HTTPクライアントをSSH経由で使用した。認証設定、authorized_keys、sshd、ルーターは変更していない。外部インターネットへ公開していない。

同じBonsai GGUF・同じrendered promptをllama.cppにも渡したところ、入力数は日本語41 / tool宣言130 tokensで一致した。日本語system文の反復と192-token上限はllama.cppでも再現し、TensorFold固有の現象とは断定できない。一方、tool例のllama.cpp CLIは`{"name":"add","args":{"a":12,"b":13}}`を生成した。これはCLI本文の確認で、llama.cpp APIのtool_calls検証ではない。両エンジンのdense量子化・計算順序の差を含むため、差の原因を断定しない。生ログは`benchmarks/raw/20261202-llama-bonsai-japanese/`と`20261202-llama-bonsai-tools/`。

生成上限だけを192から512へ増やした1回の追試でも、構造化tool_callsはなくthinkingが反復した。HTTP 200、入力130、生成512、finish_reason=length、decode 21.2 tok/s。単純な生成上限不足では解消しなかった。要求・応答・実行スクリプトは`benchmarks/raw/20261202-api-tool-budget512/`。この追試の終了後も専用サーバーは停止した。
