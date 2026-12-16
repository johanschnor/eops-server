FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd -r -u 10001 eops && mkdir -p /data && chown eops /data
USER eops
ENV EOPS_DATA_DIR=/data PORT=8080
EXPOSE 8080
VOLUME ["/data"]
CMD ["eops-server"]
