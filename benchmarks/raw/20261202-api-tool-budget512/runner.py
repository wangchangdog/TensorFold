import json
from pathlib import Path
import subprocess
import time
import urllib.request

out = Path('api-tool-budget512')
out.mkdir(exist_ok=False)
body = json.loads(Path('tool-request.json').read_text())
body['max_tokens'] = 512
(out / 'request.json').write_text(json.dumps(body, indent=2))
command = ['python3', 'measure-ps5-run.py', '--output', str(out / 'server'), '--timeout', '180', '--', './vulkan_tf-api-validation', 'serve', 'models/bonsai_6g1-step60.gguf', '--host', '127.0.0.1', '--port', '8080', '--name', 'ps5-vulkan-tf', '--max-context', '1024', '--device', '0']
with (out / 'sampler.log').open('x') as log:
    process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            if process.poll() is not None:
                raise RuntimeError('server exited during startup')
            try:
                with urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError('server startup timeout')
        start = time.monotonic()
        request = urllib.request.Request('http://127.0.0.1:8080/v1/chat/completions', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=90) as response:
            result = {'status': response.status, 'response': json.load(response), 'elapsed_seconds': time.monotonic() - start}
        (out / 'response.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
        print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        process.terminate()
        try:
            process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
