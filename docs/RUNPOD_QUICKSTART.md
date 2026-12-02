# RunPod quick start (with VS Code)

How to run TransformX on a rented RunPod GPU pod and work on it from VS Code, step by step. For a
company server, use [Docker](DOCKER.md) or the [operations guide](OPERATIONS.md) instead.

## 1. Create the pod

1. **SSH key, once per computer.** In PowerShell on your laptop run `ssh-keygen -t ed25519` and
   press Enter at every question. Pressing Enter at the passphrase question leaves the key without
   one; a key with a passphrase works too, but you must remember it. Then show the public key with
   `Get-Content $HOME\.ssh\id_ed25519.pub` and copy that line into RunPod → **Settings → SSH Public
   Keys**.
2. **Deploy a GPU pod:**
   - GPU: 48 GB (L40S or A6000).
   - Template: a PyTorch/CUDA template (Ubuntu).
   - **Volume disk: 200 GB, mounted at `/workspace`.** Only the volume survives when the pod is
     stopped; without one, stopping the pod deletes everything.
   - Expose TCP port 22.
3. When the pod runs, click **Connect** and copy the line under **SSH over exposed TCP**, for
   example `ssh root@203.0.113.7 -p 18154 -i ~/.ssh/id_ed25519`.

**Check the pod's internet speed before installing.** The install downloads about 100 GB. On the
pod:

```bash
curl -sL -o /dev/null -w '%{speed_download}\n' --max-time 20 \
  https://huggingface.co/Qwen/Qwen2.5-0.5B/resolve/main/model.safetensors
```

The result is in bytes per second. Below about 20000000 (20 MB/s), the install takes many hours:
delete the pod and create one in another data centre.

## 2. Connect VS Code

1. In VS Code, install the **Remote - SSH** extension (Microsoft).
2. `Ctrl+Shift+P` → **Remote-SSH: Open SSH Configuration File** → `C:\Users\<you>\.ssh\config`, and
   add (with your pod's address and port):

   ```
   Host transformx-pod
       HostName 203.0.113.7
       Port 18154
       User root
       IdentityFile ~/.ssh/id_ed25519
       LocalForward 8080 localhost:8080
   ```

   `LocalForward` makes the website on the pod open on your laptop at http://localhost:8080.
3. `Ctrl+Shift+P` → **Remote-SSH: Connect to Host** → `transformx-pod` → **Linux**.
4. Open a terminal in VS Code (`` Ctrl+` ``). Commands typed there run on the pod.

## 3. Install (first time on a new pod, about an hour)

```bash
git clone https://github.com/JubayerRafin/Document-Transformation.git /workspace/transformx-app
cd /workspace/transformx-app
bash tools/gpu/setup_transformx.sh pii
bash tools/gpu/setup_full_pipeline.sh
bash tools/gpu/setup_vllm.sh
curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && apt-get install -y nodejs
npm --prefix frontend ci && npm --prefix frontend run build
```

Then **File → Open Folder → `/workspace/transformx-app`** to see the code in VS Code.

## 4. Start

```bash
cd /workspace/transformx-app
bash tools/gpu/start_site.sh
```

The first start takes 5–10 minutes (the GPU kernels are compiled once); later starts take 2–3
minutes. Then open http://localhost:8080 on your laptop. Optional: set a password or PIN with
`python3 tools/service/site_access.py set`.

Check that everything answers:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/v1/system   # 200 (401 with a password)
curl -s http://127.0.0.1:8000/v1/models | head -c 100; echo               # PII model
curl -s http://127.0.0.1:8010/v1/models | head -c 100; echo               # translation model
nvidia-smi
```

## 5. Stop, update, restart the pod

- **Stop:** `bash tools/gpu/stop_site.sh --models` (waits for running jobs, then frees the GPU).
- **Update:** `git pull && npm --prefix frontend run build && bash tools/gpu/start_site.sh --restart`.
- **After the pod was stopped and started in RunPod:**
  - its address and port change: update `HostName` and `Port` in the SSH config;
  - RunPod keeps `/workspace` but not the system packages. Run `bash tools/gpu/setup_full_pipeline.sh`
    again (LibreOffice, fonts, Tesseract; a few minutes), and reinstall Node.js only to rebuild the
    website;
  - then `bash tools/gpu/start_site.sh`.

## When something does not work

| What you see | What to do |
|---|---|
| The website does not open | Is VS Code still connected (the port forward closes with it)? `tail -50 /workspace/transformx-site.log` |
| A model server did not start | `nvidia-smi` (another program on the GPU?); `ollama ps` and `ollama stop <model>`; `tail -50 /workspace/vllm*.log` |
| `Permission denied (publickey)` | The pod does not have your public key: add it in RunPod's settings and restart the pod, or paste it into `~/.ssh/authorized_keys` from RunPod's web terminal |

More in the [operations guide](OPERATIONS.md#troubleshooting).
