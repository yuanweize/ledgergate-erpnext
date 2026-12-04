FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock && groupadd -g 10001 ledgergate && useradd --no-log-init -u 10001 -g 10001 -d /nonexistent -s /usr/sbin/nologin ledgergate && install -d -o 10001 -g 10001 -m 700 /state
COPY src/ /app/src/
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python","-m","ledgergate.cli"]
CMD ["serve","--host","0.0.0.0","--port","8080"]

FROM runtime AS test
USER root
COPY requirements-test.lock /tmp/requirements-test.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-test.lock
COPY tests/ /app/tests/
USER 10001:10001
ENTRYPOINT ["python","-m","pytest","-q","-p","no:cacheprovider"]
CMD ["/app/tests"]

FROM runtime AS production
