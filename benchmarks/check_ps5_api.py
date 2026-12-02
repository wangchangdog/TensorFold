#!/usr/bin/env python3
"""Exercise an already-running loopback API; save every request and response."""
import argparse
import http.client
import json
from pathlib import Path
import time


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--output", required=True)
    ap.add_argument("--model", default="ps5-vulkan-tf")
    ap.add_argument("--extended", action="store_true", help="Also test a 512+ token prefix (requires context >= 1024)")
    args = ap.parse_args()
    target = Path(args.output)
    target.mkdir(parents=True, exist_ok=False)
    results = []

    def request(name, path, body=None, raw=None, stream=False, cancel=False):
        connection = http.client.HTTPConnection("127.0.0.1", args.port, timeout=60)
        payload = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        start = time.monotonic()
        record = {"name": name, "path": path, "request": body, "raw_request": raw.decode() if raw else None}
        chunks = []
        try:
            connection.request("POST" if payload is not None else "GET", path, payload,
                               {"Content-Type": "application/json"} if payload is not None else {})
            response = connection.getresponse()
            record["status"] = response.status
            record["headers"] = dict(response.getheaders())
            if stream and response.status == 200:
                first_token = None
                total_bytes = 0
                while True:
                    line = response.readline()
                    if not line:
                        break
                    total_bytes += len(line)
                    if total_bytes > 2_000_000:
                        raise ValueError("response exceeded limit")
                    text = line.decode().strip()
                    if not text.startswith("data: "):
                        continue
                    data = text[6:]
                    chunks.append(data)
                    if data == "[DONE]":
                        break
                    item = json.loads(data)
                    choices = item.get("choices", [])
                    delta = choices[0].get("delta", {}) if choices else {}
                    if delta.get("content") or delta.get("reasoning_content"):
                        if first_token is None:
                            first_token = time.monotonic() - start
                        if cancel:
                            record["cancelled_after_first_token"] = True
                            break
                record["chunks"] = chunks
                record["first_token_seconds"] = first_token
            else:
                data = response.read(2_000_001)
                if len(data) > 2_000_000:
                    raise ValueError("response exceeded limit")
                try:
                    record["response"] = json.loads(data)
                except ValueError:
                    record["response_text"] = data.decode(errors="replace")
            response.close()
        except Exception as error:
            record["error"] = repr(error)
        finally:
            connection.close()
        record["elapsed_seconds"] = time.monotonic() - start
        (target / f"{name}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
        results.append(record)
        print(name, record.get("status"), record.get("error", ""), flush=True)
        return record

    def chat(messages, **extra):
        return {"model": args.model, "messages": messages, "max_tokens": 192,
                "temperature": 0, "reasoning_effort": "none", **extra}

    request("health", "/health")
    request("models", "/v1/models")
    request("invalid-json", "/v1/chat/completions", raw=b"{")
    request("empty-messages", "/v1/chat/completions", body=chat([]))
    request("wrong-messages-type", "/v1/chat/completions", body=chat("hello"))
    request("wrong-message-type", "/v1/chat/completions", body=chat([42]))
    messages = [{"role": "system", "content": "Answer concisely."},
                {"role": "user", "content": "What is 12 multiplied by 13? Answer with the number only."}]
    first = request("math", "/v1/chat/completions", body=chat(messages))
    request("math-repeat", "/v1/chat/completions", body=chat(messages))
    if first.get("status") == 200:
        answer = first.get("response", {}).get("choices", [{}])[0].get("message", {}).get("content", "156")
        request("multi-turn", "/v1/chat/completions", body=chat(messages + [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": "Add one to that answer. Reply with the number only."}]))
    request("stream", "/v1/chat/completions", stream=True,
            body=chat([{"role": "user", "content": "Say hello in one short sentence."}],
                      stream=True, stream_options={"include_usage": True}))
    request("system-japanese", "/v1/chat/completions", body=chat([
        {"role": "system", "content": "必ず日本語で、短い一文だけを回答してください。"},
        {"role": "user", "content": "Say thank you to a friend."}]))
    request("tools", "/v1/chat/completions", body=chat([
        {"role": "user", "content": "Call the add tool with a=12 and b=13. Do not calculate it yourself."}],
        tools=[{"type": "function", "function": {"name": "add", "description": "Add two integers.",
                "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                               "required": ["a", "b"]}}}]))
    request("cancel-stream", "/v1/chat/completions", stream=True, cancel=True,
            body=chat([{"role": "user", "content": "Count from 1 to 1000, one number per line."}],
                      max_tokens=384, stream=True))
    request("health-after-cancel", "/health")
    if args.extended:
        long_text = "Use these records to answer the final question.\n" + "The sky is blue and the grass is green.\n" * 50
        long_messages = [{"role": "system", "content": long_text},
                         {"role": "user", "content": "What is 12 multiplied by 13? Give only the number."}]
        request("prefix-first", "/v1/chat/completions", body=chat(long_messages, max_tokens=96))
        request("prefix-repeat", "/v1/chat/completions", body=chat(long_messages, max_tokens=96))
        request("system-japanese-short", "/v1/chat/completions", body=chat([
            {"role": "system", "content": "Reply in Japanese."},
            {"role": "user", "content": "Say thank you to a friend in one short sentence."}], max_tokens=256))
    (target / "summary.json").write_text(json.dumps([
        {k: v for k, v in r.items() if k in ("name", "status", "error", "elapsed_seconds", "first_token_seconds", "cancelled_after_first_token")}
        for r in results], indent=2) + "\n")
    invalid = {"invalid-json", "empty-messages", "wrong-messages-type", "wrong-message-type"}
    failures = [r["name"] for r in results if "error" in r or r.get("status") != (400 if r["name"] in invalid else 200)]
    (target / "transport-checks.json").write_text(json.dumps({"failures": failures}, indent=2) + "\n")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
