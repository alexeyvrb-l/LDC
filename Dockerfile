FROM python:3.11-slim AS builder

WORKDIR /app
COPY requirements.txt .

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && pip wheel --no-cache-dir --no-deps -r requirements.txt -w /wheels

RUN apt-get purge -y build-essential \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV TMP_DIR=/tmp/ldc

RUN apt-get update && apt-get install -y --no-install-recommends locales \
    && sed -i 's/# ru_RU.UTF-8 UTF-8/ru_RU.UTF-8 UTF-8/' /etc/locale.gen && locale-gen \
    && rm -rf /var/lib/apt/lists/*

ENV LANG=ru_RU.UTF-8
ENV LC_ALL=ru_RU.UTF-8

WORKDIR /app
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/* && rm -rf /wheels

COPY core /app/core
COPY interface /app/interface
COPY whitelist.txt /app/
RUN mkdir -p $TMP_DIR

EXPOSE 8000
CMD ["uvicorn", "interface.main:app", "--host", "0.0.0.0", "--port", "8000"]
