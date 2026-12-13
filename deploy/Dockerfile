# One robot's home: the gateway (the robot connects to it) and the brain.
# Build from the kit root:  docker build -f deploy/Dockerfile -t stackchan-home .
# Run it three times from this one image (see deploy/README.md): `gateway`, `brain`
# and `mind`, sharing localhost and one /profile volume.
FROM python:3.12-slim AS src
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /kit
COPY fork/ fork/
# The gateway is the pinned upstream source plus this kit's patch (firmware is not needed here).
RUN git clone --filter=blob:none https://github.com/kisaragi-mochi/stackchan-mcp.git src \
 && git -C src checkout --detach "$(cat fork/UPSTREAM_BASE)" \
 && git -C src apply ../fork/bacon.patch \
 && rm -rf src/.git src/firmware

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libopus0 ca-certificates tini \
 && rm -rf /var/lib/apt/lists/*
ENV PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1 HF_HOME=/opt/hf
WORKDIR /kit
COPY brain/requirements.txt brain/requirements-optional.txt brain/
# CPU-only torch: the robot's home needs no graphics card.
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu \
      -r brain/requirements.txt -r brain/requirements-optional.txt \
      faster-whisper==1.2.1 opuslib==3.0.1 yt-dlp
# His mind: Hermes Agent, installed by its own installer (it cannot be pip-installed), pinned to
# the build the desk Mac runs (10 Dec 2026). Program and tools live in /opt/hermes; his memory
# and conversations live on the profile volume (HERMES_HOME is set by `tools/run.py mind`).
ARG HERMES_REF=516e2614f4ea736b2b081e6542aa78a11fa8b108
# Hermes refuses to run from an install another user owns, so the robot's user installs it.
RUN apt-get update && apt-get install -y --no-install-recommends git curl xz-utils bash procps \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -m -u 10001 robot && mkdir -p /opt/hermes && chown robot /opt/hermes
USER robot
RUN git clone --filter=blob:none https://github.com/NousResearch/hermes-agent.git /tmp/hermes-src \
 && git -C /tmp/hermes-src checkout --detach "${HERMES_REF}" \
 && HOME=/opt/hermes bash /tmp/hermes-src/scripts/install.sh --commit "${HERMES_REF}" \
      --hermes-home /opt/hermes --dir /opt/hermes/hermes-agent \
      --non-interactive --skip-browser --skip-computer-use --no-gateway-service \
 && rm -rf /tmp/hermes-src /opt/hermes/.cache /opt/hermes/cache/uv /opt/hermes/cache/pnpm \
 && mkdir -p /opt/hermes/profiles && ln -s /profile/hermes /opt/hermes/profiles/bacon
USER root
RUN printf '#!/bin/sh\nexec /opt/hermes/hermes-agent/.hermes/bin/hermes "$@"\n' > /usr/local/bin/hermes \
 && chmod +x /usr/local/bin/hermes
ENV HERMES_RUNTIME_DIR=/opt/hermes/tools
COPY --from=src /kit/src/gateway src/gateway
RUN pip install -e src/gateway \
 && ln -s "$(python -c 'import claude_agent_sdk, os; print(os.path.join(os.path.dirname(claude_agent_sdk.__file__), "_bundled", "claude"))')" /usr/local/bin/claude
# The speech-to-text model is part of the image, so a restart never waits on a download.
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8')"
# So are the voice-check (ECAPA) and music (CLAP) models: no download at start.
ENV BACON_VOICE_MODEL_DIR=/opt/models/ecapa
RUN python -c "from speechbrain.inference.speaker import EncoderClassifier; EncoderClassifier.from_hparams(source='speechbrain/spkrec-ecapa-voxceleb', savedir='/opt/models/ecapa')" \
 && python -c "from transformers import ClapModel, ClapProcessor; m='laion/larger_clap_music_and_speech'; ClapProcessor.from_pretrained(m); ClapModel.from_pretrained(m)" \
 && rm -rf /opt/hf/xet && du -sh /opt/hf/hub/* /opt/models/*
COPY brain/ brain/
COPY tools/ tools/
COPY avatar/ avatar/
COPY models/ models/
COPY assets/ assets/
COPY deploy/front.py deploy/front.py
COPY mcp-headers.sh ./
RUN mkdir -p /profile && chown -R robot /profile && chmod -R a+rX /opt/hf /opt/models
USER robot
# Everything that is this robot's own lives in /profile (mount a volume there).
# HOME is inside it too, so the clips the gateway hands to the brain are shared.
ENV BACON_PROFILE=/profile HOME=/profile/home HF_HUB_OFFLINE=1 \
    HOST=127.0.0.1 MCP_HTTP_HOST=127.0.0.1 BACON_VIDEO_DIR=/profile/videos BACON_LOG_DIR=/profile/logs \
    BACON_FRONT_PORT=8080 PYTHONDONTWRITEBYTECODE=1
VOLUME /profile
# 8080 is the one port the robot needs: its WebSocket, camera uploads and /health (deploy/front.py).
EXPOSE 8080
ENTRYPOINT ["tini", "--", "python", "tools/run.py"]
CMD ["gateway"]
