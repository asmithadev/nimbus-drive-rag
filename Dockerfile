FROM python:3.12-slim
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home nimbus && mkdir data && chown nimbus data
COPY api api
COPY processing processing
COPY embedding embedding
COPY connectors connectors
COPY search search
COPY web web
USER nimbus
ENV OLLAMA_URL=http://host.docker.internal:11434
EXPOSE 8130
CMD ["python","-m","uvicorn","api.main:app","--host","0.0.0.0","--port","8130"]
