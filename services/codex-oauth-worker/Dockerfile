FROM node:22-bookworm-slim AS node-runtime

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --system aether && useradd --system --gid aether --home /app aether
WORKDIR /app

COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
RUN node --version

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./
COPY aether_worker ./aether_worker
COPY THIRD_PARTY_LICENSES.md ./

USER aether
EXPOSE 8090
CMD ["gunicorn", "--bind", "0.0.0.0:8090", "--workers", "1", "--threads", "8", "--timeout", "900", "app:app"]
