FROM python:3.14-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_HOST=0.0.0.0 APP_LOG_FILE=false
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.txt
RUN groupadd --gid 10001 olea \
    && useradd --uid 10001 --gid olea --no-create-home olea

COPY alembic.ini main.py ./
COPY alembic/ ./alembic/
COPY answers/ ./answers/
COPY auth/ ./auth/
COPY core/ ./core/
COPY entries/ ./entries/
COPY infrastructure/ ./infrastructure/
COPY mood/ ./mood/
COPY questions/ ./questions/
COPY users/ ./users/

USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec python -m core.run"]
