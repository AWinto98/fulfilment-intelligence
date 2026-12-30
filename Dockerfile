# Exact version tags; refresh deliberately after native + container verification.
FROM node:22.16.0-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY app/dispatch.js /build/app/dispatch.js
COPY app/dispatch.css /build/app/dispatch.css
COPY app/workspace.css /build/app/workspace.css
RUN npm run build

FROM python:3.12.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/fulfilment/src:/opt/fulfilment \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 MKL_NUM_THREADS=4 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
WORKDIR /opt/fulfilment
COPY requirements-release.txt ./
RUN python -m pip install --no-cache-dir --no-deps -r requirements-release.txt \
    && python -m pip check \
    && groupadd --gid 10001 fulfilment \
    && useradd --uid 10001 --gid 10001 --create-home fulfilment
COPY src/ src/
COPY app/ app/
COPY policies/ policies/
COPY reports/evaluation.json reports/evaluation.json
COPY scripts/check_investigations.py scripts/check_investigations.py
COPY sql/08_api/migrate.sql sql/08_api/migrate.sql
COPY scripts/compose_seed.py scripts/compose_seed.py
COPY scripts/container-entrypoint.sh scripts/container-entrypoint.sh
COPY --from=frontend /build/frontend/dist/ frontend/dist/
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
# API stays on shared container loopback. Publish only the UI on host loopback.
ENTRYPOINT ["/bin/sh", "/opt/fulfilment/scripts/container-entrypoint.sh"]
CMD ["api"]
