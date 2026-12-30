# Two images. The server and its media worker share the first one. The speech worker adds the two packages its model needs, so
# the container with the login doesn't have them. Everything is pinned by checksum.
FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base

FROM base AS wheels
COPY packages/build.txt packages/requirements.txt packages/speech.txt /
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore --no-deps --require-hashes -r /build.txt \
 && pip wheel --no-cache-dir --disable-pip-version-check --no-deps --no-build-isolation --require-hashes -w /wheels -r /requirements.txt \
 && pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore --no-deps --require-hashes --target /speech -r /speech.txt

FROM base AS server
LABEL org.opencontainers.image.source="https://github.com/TheAbider/GhostWriter" org.opencontainers.image.licenses="MIT"
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels \
    pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore --no-index --no-deps /wheels/*.whl \
 && pip uninstall -q -y --root-user-action=ignore pip
COPY ghostwriter /app/ghostwriter
# the folders the volumes start with. 10077 is the server, 10078 media, 10080 speech, 10081 the keys, and 10079 is the group
# they share for the sockets
RUN python -m compileall -q /app/ghostwriter \
 && printf '#!/bin/sh\nexec python -m ghostwriter "$@"\n' > /usr/local/bin/ghostwriter && chmod 755 /usr/local/bin/ghostwriter \
 && install -d -m 700 -o 10077 -g 10077 /data/private && install -d -m 755 /data/config \
 && install -d -m 750 -o 10078 -g 10079 /run/media \
 && install -d -m 750 -o 10080 -g 10079 /run/speech \
 && install -d -m 750 -o 10081 -g 10079 /run/keys \
 && install -d -m 755 -o 10080 -g 10079 /model
WORKDIR /app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10077:10077
ENTRYPOINT ["ghostwriter"]
CMD ["serve"]

FROM server AS speech
COPY --from=wheels /speech /usr/local/lib/python3.13/site-packages
CMD ["speech"]

FROM server
