# Image de l'agent analyste-de-cours : worker Agents SDK + TeX Live pour compiler la fiche.
FROM ghcr.io/astral-sh/uv:0.11-debian-slim

# Certificats TLS pour les serveurs Mistral + TeX Live (pdflatex, babel français) pour la fiche.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
      texlive-latex-base texlive-latex-recommended texlive-latex-extra \
      texlive-fonts-recommended texlive-lang-french \
 && rm -rf /var/lib/apt/lists/*

ENV UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    PATH="/app/.venv/bin:$PATH"

# Sessions durables : maximum autorisé en déploiement géré (7 jours).
ENV AGENTS_SDK_IDLE_TIMEOUT_SECONDS=604800 \
    AGENTS_SDK_LIFETIME_LIMIT_SECONDS=604800

WORKDIR /app
COPY . .
RUN uv sync --frozen --no-dev \
 && useradd --create-home --shell /usr/sbin/nologin agent \
 && chown -R agent:agent /app

USER agent

CMD ["agents", "run-worker"]
