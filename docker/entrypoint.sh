#!/usr/bin/env bash
# The container's start: link the image's environments into /workspace, download the models on the
# first start, start TransformX (tools/gpu/start_site.sh), and stop it cleanly when the container stops.
set -euo pipefail
app=/opt/transformx/app
cd "$app"

nvidia-smi >/dev/null 2>&1 || {
  echo "No GPU is visible in this container. Start it with --gpus all (and the NVIDIA Container Toolkit)."
  exit 1
}

mkdir -p /workspace/models /workspace/jobs /workspace/transformx-cache/ocr /workspace/transformx-full-jobs
# The settings file lives in the volume (TRANSFORMX_SETTINGS); the first start puts the commented
# example there to edit (every line is optional, so as it is it changes nothing).
settings="${TRANSFORMX_SETTINGS:-/workspace/transformx.toml}"
[ -f "$settings" ] || cp configs/transformx.example.toml "$settings"
# The scripts expect the environments in /workspace; they stay in the image and are linked here.
for env in paddle-env transformx-engine transformx-babeldoc vllm-env; do
  target="/workspace/$env"
  if [ -L "$target" ] || [ ! -e "$target" ]; then ln -sfn "/opt/transformx/$env" "$target"; fi
done

# The models, once: about 45 GB (TRANSFORMX_HIGH_QUALITY_SETUP=1 adds the 27B model, about 55 GB more).
if [ ! -f /workspace/models/qwen3.5-9b-fp8/config.json ] || [ ! -f /workspace/models/translategemma-12b/.verified ] \
    || { [ "${TRANSFORMX_HIGH_QUALITY_SETUP:-0}" = 1 ] && [ ! -f /workspace/models/translategemma-27b/.verified ]; }; then
  echo "Downloading the models into /workspace/models (first start only; this takes a while)..."
  bash tools/gpu/setup_vllm.sh || echo "The model download did not finish (see above); TransformX will try to start anyway."
fi

# Inside the container the site listens on 0.0.0.0; the port you publish decides who reaches it.
# Without a password, publish it on 127.0.0.1 only and use an SSH tunnel (docs/DOCKER.md).
if [ -z "${TRANSFORMX_PASSWORD:-}" ] && [ ! -s "${TRANSFORMX_PASSWORD_FILE:-/workspace/transformx-password}" ]; then
  echo "No password set: anyone who reaches the published port can use TransformX."
  echo "Set one with: docker exec -it <container> python3 tools/service/site_access.py set"
  export TRANSFORMX_ALLOW_NO_PASSWORD=1
fi

stop() {
  echo "Stopping TransformX..."
  bash tools/gpu/stop_site.sh --now --models || true
  exit 0
}
trap stop TERM INT

if ! bash tools/gpu/start_site.sh; then
  # Stay up so the cause can be read (docker logs, or docker exec into the container); a container
  # that exits at once would only restart into the same failure.
  echo "TransformX did not start. The last lines of each log:"
  for log in /workspace/vllm.log /workspace/vllm-translation.log /workspace/transformx-site.log; do
    [ -f "$log" ] && { echo "--- $log"; tail -n 40 "$log"; }
  done
  echo "Fix the cause, then run: docker restart <container>"
fi
# Keep the container running while the site runs (the watchdog starts again whatever stops).
touch /workspace/transformx-site.log
tail -n 0 -F /workspace/transformx-site.log &
wait $!
