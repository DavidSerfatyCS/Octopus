FROM python:3.12-slim

RUN pip install --no-cache-dir pytest==8.3.5 \
    && useradd --create-home --uid 10001 octopus \
    && mkdir -p /work /out \
    && chown octopus:octopus /work /out

WORKDIR /work
USER octopus

