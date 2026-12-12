FROM python:3.12-slim
WORKDIR /app
COPY odis.py .
COPY modules/ modules/
ENV ODIS_HOME=/data
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001
ENTRYPOINT ["python", "odis.py"]
