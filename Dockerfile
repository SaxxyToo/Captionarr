# Captionarr container images. One Dockerfile, three targets:
#
#   docker build -t captionarr:cpu .                     # CPU, the default (last stage)
#   docker build -t captionarr:gpu --target gpu .        # the same code with CUDA 12 cuBLAS and cuDNN 9
#   docker build -t captionarr:web --target web .        # the web interface, without FFmpeg and speech
#
# Models are never copied into an image. They live in the /models volume and are fetched by
# tools/provision_model.py, the only code in the project that opens a network connection.
#
# The base image is pinned by tag and digest (the multi-architecture index), and the direct speech
# packages are pinned by requirements-speech.txt. Transitive packages and Debian's ffmpeg are not
# pinned yet. The requirements file is copied before the code so a code change does not reinstall them.

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /app /models /config /media

WORKDIR /app

FROM base AS speech
COPY requirements-speech.txt /app/requirements-speech.txt
RUN python3 -m pip install --no-cache-dir -r requirements-speech.txt

FROM speech AS gpu
# faster-whisper / CTranslate2 4.9.1 needs cuBLAS for CUDA 12 and cuDNN 9. The Python wheels land in
# site-packages/nvidia/<lib>/lib, which is not on the loader's path unless it is named here.
RUN python3 -m pip install --no-cache-dir \
      nvidia-cublas-cu12==12.9.3.13 \
      nvidia-cudnn-cu12==9.29.0.40
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.13/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.13/site-packages/nvidia/cudnn/lib
COPY . /app
VOLUME ["/models", "/config", "/media"]
CMD ["python3", "-B", "tools/check_install.py", "--state", "/config/state"]

FROM node:24-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS pages
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements-web.txt ./
RUN python3 -m pip install --no-cache-dir --disable-pip-version-check -r requirements-web.txt
COPY captionarr ./captionarr
COPY --from=pages /web/dist ./web/dist
# Without an option it shows made-up data. compose.yaml names the library.
CMD ["python3", "-m", "captionarr.web", "--in-container"]

FROM speech AS cpu
COPY . /app
VOLUME ["/models", "/config", "/media"]
CMD ["python3", "-B", "tools/check_install.py", "--state", "/config/state"]
