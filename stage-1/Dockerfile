FROM python:3.12-alpine
ENV PORT=8080 \
    DATA_DIR=/data \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY exposure /app/exposure
RUN mkdir -p /data && python -m compileall -q /app/exposure
EXPOSE 8080
CMD ["python", "-m", "exposure"]
