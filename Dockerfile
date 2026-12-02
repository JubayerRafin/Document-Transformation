# TransformX as one container image for an NVIDIA GPU server (docs/DOCKER.md).
#
# The image holds the code, the website and every Python environment (about 20 GB). The models
# (about 45 GB) are downloaded on the first start into the /workspace volume and kept there, with
# the jobs, logs and the website's password. Build:
#
#   docker build -t transformx .
#
# The engine environments mirror tools/gpu/setup_transformx.sh, setup_full_pipeline.sh and
# setup_vllm.sh, without their GPU checks (a build has no GPU); docker/entrypoint.sh checks the GPU
# when the container starts.

# --- the website (Next.js static export) ----------------------------------------------------------
FROM node:22-bookworm-slim AS website
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- the server --------------------------------------------------------------------------------------
# NVIDIA's CUDA 13.0 developer image (Ubuntu 24.04): vLLM's PyTorch is built for CUDA 13.0, and on the
# first start vLLM compiles attention kernels with nvcc (FlashInfer), so the CUDA compiler must be there.
FROM nvidia/cuda:13.0.2-devel-ubuntu24.04
ARG PADDLE_CUDA=cu126
ENV DEBIAN_FRONTEND=noninteractive \
    NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_INSTALL_DIR=/opt/transformx/python \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1

# System packages: Python (with its headers: vLLM's Triton compiles a small CUDA helper on the first
# start), LibreOffice (Word and PowerPoint), fonts for all eleven languages,
# Tesseract (Bengali, Arabic, Hindi, Japanese and Chinese scans), and the tools the start scripts use.
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv python3-pip python3-dev ca-certificates curl zstd git gcc g++ procps util-linux \
      libglib2.0-0 libgl1 libgomp1 fontconfig \
      libreoffice-writer libreoffice-impress fonts-noto-cjk fonts-noto-core fonts-dejavu-core \
      tesseract-ocr tesseract-ocr-ben tesseract-ocr-ara tesseract-ocr-script-beng tesseract-ocr-hin \
      tesseract-ocr-jpn tesseract-ocr-chi-sim \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m pip install --no-cache-dir --break-system-packages 'uv>=0.5,<1'

WORKDIR /opt/transformx/app
COPY requirements-deep-doc.txt requirements-transformation.txt ./

# OCR and the website's server: PaddleOCR on the GPU (setup_transformx.sh).
RUN python3 -m venv /opt/transformx/paddle-env \
    && /opt/transformx/paddle-env/bin/python -m pip install --no-cache-dir --upgrade pip \
    && /opt/transformx/paddle-env/bin/python -m pip install --no-cache-dir --no-compile paddlepaddle-gpu==3.3.0 \
         -i "https://www.paddlepaddle.org.cn/packages/stable/${PADDLE_CUDA}/" \
    && /opt/transformx/paddle-env/bin/python -m pip install --no-cache-dir --no-compile paddleocr==3.7.0 \
         'paddlex[ocr-core]==3.7.2' pymupdf==1.27.2.2 \
         'fastapi>=0.115,<1' 'uvicorn>=0.30,<1' 'python-multipart>=0.0.18,<1'

# The document engine and BabelDOC (setup_full_pipeline.sh), with BabelDOC's layout model on the GPU.
RUN uv python install 3.11 \
    && uv venv --python 3.11 /opt/transformx/transformx-engine \
    && uv venv --python 3.11 /opt/transformx/transformx-babeldoc \
    && uv pip install --python /opt/transformx/transformx-engine/bin/python torch torchvision \
         --index-url https://download.pytorch.org/whl/cu128 \
    && uv pip install --python /opt/transformx/transformx-engine/bin/python -r requirements-deep-doc.txt \
         'docling-core==2.85.0' 'pymupdf==1.27.2.2' 'Pillow>=11,<13' 'python-docx>=1.1,<2' 'python-pptx>=1,<2' \
    && uv pip install --python /opt/transformx/transformx-babeldoc/bin/python -r requirements-transformation.txt \
         'pymupdf==1.28.2' \
    && uv pip uninstall --python /opt/transformx/transformx-babeldoc/bin/python onnxruntime \
    && uv pip install --python /opt/transformx/transformx-babeldoc/bin/python 'onnxruntime-gpu[cuda,cudnn]==1.22.0'

# The model servers (setup_vllm.sh); the models themselves come on the first start.
RUN uv venv -p 3.12 /opt/transformx/vllm-env \
    && VIRTUAL_ENV=/opt/transformx/vllm-env uv pip install 'vllm==0.33.0'

# Files the engine otherwise fetches during the first jobs: BabelDOC's fonts and layout model, and
# the PaddleOCR models (downloaded here on the CPU; they run on the GPU).
RUN /opt/transformx/transformx-babeldoc/bin/python -c 'from babeldoc.assets.assets import warmup; warmup()' \
    && /opt/transformx/paddle-env/bin/python -c "from paddleocr import TextDetection, TextRecognition; \
TextDetection(model_name='PP-OCRv5_server_det', device='cpu'); \
[TextRecognition(model_name=n, device='cpu') for n in ('en_PP-OCRv5_mobile_rec', 'PP-OCRv5_server_rec', \
'korean_PP-OCRv5_mobile_rec', 'arabic_PP-OCRv5_mobile_rec', 'devanagari_PP-OCRv5_mobile_rec', 'latin_PP-OCRv5_mobile_rec')]" \
    || echo 'OCR models were not downloaded now; the first scanned page will fetch them.'

# The application and its built website.
COPY backend/ backend/
COPY extraction/ extraction/
COPY transformation/ transformation/
COPY tools/ tools/
COPY configs/ configs/
COPY config/ config/
COPY docker/ docker/
COPY README.md LICENSE ./
COPY --from=website /src/frontend/out frontend/out
RUN sed -i 's/\r$//' tools/gpu/*.sh docker/*.sh && chmod +x tools/gpu/*.sh docker/*.sh

# Jobs, logs, models and the password live in /workspace, a volume: give it a host folder or a
# named volume so they survive a new container (docs/DOCKER.md).
ENV TRANSFORMX_JOBS=/workspace/jobs \
    TRANSFORMX_SETTINGS=/workspace/transformx.toml \
    TRANSFORMX_HOST=0.0.0.0 \
    TRANSFORMX_PORT=8080 \
    UV_CACHE_DIR=/workspace/uv-cache
VOLUME ["/workspace"]
EXPOSE 8080
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=60s --timeout=10s --start-period=60m --retries=3 \
  CMD curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/v1/system | grep -qE '^(200|401)$'
ENTRYPOINT ["/opt/transformx/app/docker/entrypoint.sh"]
