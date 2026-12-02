# Running TransformX with Docker

The Docker image is the simplest way to run TransformX on the company's own GPU server. It has the
code, the website and every Python environment in it, so there are no setup scripts to run.
Without Docker, follow the [operations guide](OPERATIONS.md#installing) instead. Both run the
same software.

## What the server needs

- Linux with an NVIDIA GPU of 40 GB or more (L40S, A6000, A100, H100). 24 GB (RTX 4090) works, with
  the two models taking turns on the GPU.
- The NVIDIA driver (`nvidia-smi` works), Docker, and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
  which lets containers use the GPU.
- About 120 GB of free disk: about 40 GB for the image (a 20 GB download), 45 GB for the models, the rest for jobs.
- Internet access on the first start, to download the models. Later starts need none.

## Start it

```bash
docker run -d --name transformx --gpus all --restart unless-stopped \
  -p 127.0.0.1:8080:8080 \
  -v /srv/transformx:/workspace \
  ghcr.io/jubayerrafin/document-transformation:latest
```

- `--gpus all` gives the container the GPU.
- `--restart unless-stopped` starts it again when the server boots or the container stops.
- `-p 127.0.0.1:8080:8080` publishes the website on the server itself only. People reach it through
  an SSH tunnel: `ssh -L 8080:localhost:8080 user@<server>`, then http://localhost:8080.
- `-v /srv/transformx:/workspace` keeps the models, jobs, logs and password in `/srv/transformx` on
  the server. A new container (after an update) finds them there.

The first start downloads the models (about 45 GB) and then compiles GPU kernels, which takes
5–10 minutes. Follow it with:

```bash
docker logs -f transformx
```

It is ready when the log shows `TransformX website:`. Later starts take 2–3 minutes.

## Password or PIN

Until a password or PIN is set, **the website has no sign-in page** and opens straight to the upload
screen. That is safe while the port is published on `127.0.0.1` only and people use an SSH tunnel (the
`docker run` command above). Set the password or PIN everyone uses to sign in:

```bash
docker exec -it transformx python3 tools/service/site_access.py set
```

It applies at once and is kept in the volume. To open the website on the company network instead of
through a tunnel, set the password first, then publish the port on all addresses:
`-p 8080:8080` (or the server's own address, `-p 10.0.0.5:8080:8080`). Put an HTTPS reverse proxy
in front of it on any network that is not fully trusted.

## Everyday commands

| What | Command |
|---|---|
| Is it running and healthy? | `docker ps` (the STATUS column says `healthy`) |
| Website log | `docker exec transformx tail -50 /workspace/transformx-site.log`, or `/srv/transformx/transformx-site.log` on the server |
| Stop | `docker stop -t 120 transformx` (stops the website and the model servers, frees the GPU) |
| Start again | `docker start transformx` |
| GPU use | `nvidia-smi` on the server |
| Shell inside | `docker exec -it transformx bash` (the application is in `/opt/transformx/app`) |

A job running when the container stops shows as **interrupted**; upload it again.

## Update

```bash
docker pull ghcr.io/jubayerrafin/document-transformation:latest
docker stop -t 120 transformx && docker rm transformx
# then the same docker run command as above
```

The models, jobs and password stay in the volume. Wait until no job is running first.

## Settings

Optional settings go in `/srv/transformx/transformx.toml` on the server. The first start puts the
commented example there ([configs/transformx.example.toml](../configs/transformx.example.toml)), so
it changes nothing until a line is uncommented; restart the container after a change. Environment settings can be given with `-e`, for example:

- `-e TRANSFORMX_HIGH_QUALITY_SETUP=1`: also download the higher-quality TranslateGemma 27B model
  (about 55 GB more; needs a GPU of 40 GB or more).
- `-e TRANSFORMX_SERVICE_MAX_MB=100` and `-e TRANSFORMX_MAX_PAGES=1000`: upload limits.

## Build the image yourself

```bash
git clone https://github.com/JubayerRafin/Document-Transformation.git
cd Document-Transformation
docker build -t transformx .
```

A build needs about 60 GB of free disk and takes 30–60 minutes, mostly downloads. GitHub Actions
builds and publishes the image on every version tag (`.github/workflows/docker.yml`).

## What is inside

| Path in the container | What |
|---|---|
| `/opt/transformx/app` | The application and the built website |
| `/opt/transformx/*-env`, `transformx-engine`, `transformx-babeldoc` | Python environments (linked into `/workspace` at start) |
| `/workspace` (volume) | Models, jobs (`jobs/`), logs, the password hash, settings |

The image has no Ollama: both models run on vLLM. The container stops TransformX cleanly when
Docker stops it (`docker/entrypoint.sh`).
