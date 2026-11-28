FROM postgres:16-trixie AS pgtools
RUN mkdir -p /pgtools/bin /pgtools/lib \
    && cp /usr/lib/postgresql/16/bin/pg_dump /usr/lib/postgresql/16/bin/pg_restore /pgtools/bin/ \
    && cp "$(ldd /pgtools/bin/pg_dump | awk '$1=="libpq.so.5" {print $3}')" /pgtools/lib/libpq.so.5

FROM python:3.12-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/fieldpulse
COPY requirements.txt ./
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends libpq5 liblz4-1 libzstd1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements.txt
COPY --from=pgtools /pgtools/bin/ /usr/local/bin/
COPY --from=pgtools /pgtools/lib/ /usr/local/lib/
RUN ldconfig && pg_dump --version && pg_restore --version
COPY . .
RUN useradd -r -u 10001 fieldpulse && mkdir /backups && chown fieldpulse /backups && chmod 700 /backups
USER fieldpulse
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
