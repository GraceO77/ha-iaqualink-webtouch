FROM python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
RUN apt-get update && apt-get install -y --no-install-recommends chromium ca-certificates fonts-liberation tzdata && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir iaqualink==0.8.0 playwright==1.66.1 paho-mqtt==2.1.0 && pip check
ENV HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /bridge
COPY *.py ./
CMD ["python", "bridge.py"]
