ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
FROM ${PYTHON_IMAGE} AS dependencies

COPY requirements.txt /tmp/requirements.txt
RUN python -m venv --without-pip /opt/venv \
    && python -m pip --python /opt/venv install --no-cache-dir \
        --require-hashes -r /tmp/requirements.txt

FROM ${PYTHON_IMAGE} AS runtime

ARG SENTRY_RELEASE
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_HOST=0.0.0.0 APP_LOG_FILE=false
ENV SENTRY_RELEASE=${SENTRY_RELEASE}
WORKDIR /app

COPY --from=dependencies /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"
RUN groupadd --gid 10001 olea \
    && useradd --uid 10001 --gid olea --no-create-home olea \
    && install -d -o olea -g olea /var/lib/olea-beat \
    && install -o olea -g olea -m 0644 /dev/null /var/lib/olea-beat/beat.lock \
    && install -d -o olea -g olea /var/lib/olea-worker-metrics \
    && install -o olea -g olea -m 0644 /dev/null /var/lib/olea-worker-metrics/.keep

COPY alembic.ini main.py ./
COPY alembic/ ./alembic/
COPY answers/ ./answers/
COPY auth/ ./auth/
COPY core/ ./core/
COPY entries/ ./entries/
COPY infrastructure/ ./infrastructure/
COPY mood/ ./mood/
COPY notifications/ ./notifications/
COPY observability/ ./observability/
COPY questions/ ./questions/
COPY templates/ ./templates/
COPY users/ ./users/

USER 10001:10001
EXPOSE 8000
CMD ["sh", "/app/observability/start-api.sh"]
