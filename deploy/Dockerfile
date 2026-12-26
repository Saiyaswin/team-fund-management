FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY deploy/linux.lock /srv/deploy/linux.lock
RUN python -m pip --isolated --disable-pip-version-check install --no-cache-dir --only-binary=:all: --require-hashes --index-url https://pypi.org/simple -r deploy/linux.lock && python -m pip check
COPY app app
COPY migrations migrations
COPY alembic.ini .
COPY deploy/runtime.py deploy/runtime.py
USER 10001:10001
ENTRYPOINT ["python","-m","deploy.runtime"]
CMD ["web"]
