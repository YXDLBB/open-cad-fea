FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYVISTA_OFF_SCREEN=true \
    OMP_NUM_THREADS=2

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.12 \
    python3.12-venv \
    python3-pip \
    calculix-ccx \
    xvfb \
    xauth \
    libgl1 \
    libglu1-mesa \
    libosmesa6 \
    libxrender1 \
    libxcursor1 \
    libxinerama1 \
    libxft2 \
    libxi6 \
    libfontconfig1 \
    libgomp1 \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN curl -LsSf https://astral.sh/uv/install.sh | sh
ENV VIRTUAL_ENV="/opt/venv"
ENV PATH="/opt/venv/bin:/root/.local/bin:${PATH}"

WORKDIR /workspace

COPY pyproject.toml uv.lock README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY src ./src
COPY configs ./configs
COPY bench ./bench
COPY skills ./skills

RUN uv venv /opt/venv --python python3.12 && \
    uv sync --frozen --no-dev --active && \
    ocf --help >/dev/null

EXPOSE 8765

ENTRYPOINT ["xvfb-run", "-a", "-s", "-screen 0 1280x1024x24"]
CMD ["ocf", "--help"]
