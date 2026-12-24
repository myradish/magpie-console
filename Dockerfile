FROM python:3.12-slim AS builder
WORKDIR /src
COPY app ./app
COPY build.py .
RUN python -B build.py

FROM python:3.12-slim
ARG WITH_SSO=0
COPY requirements-sso.txt /tmp/
RUN if [ "$WITH_SSO" = "1" ]; then python -m pip install --no-cache-dir -r /tmp/requirements-sso.txt; fi \
    && mkdir -p /state && chown 10001:10001 /state && chmod 700 /state
COPY --from=builder /src/dist/console.pyz /opt/console.pyz
ENV LISTEN=0.0.0.0 STATE_DIRECTORY=/state DISABLE_UPDATES=1
USER 10001:10001
VOLUME /state
EXPOSE 18425
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18425/magpie-console/health',timeout=3)"]
ENTRYPOINT ["python","-I","/opt/console.pyz"]
