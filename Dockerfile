FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt --disable-pip-version-check
RUN rm requirements.txt

COPY log_config.json .
COPY voices.json .

COPY main.py .

EXPOSE 8880

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8880", "--log-config", "log_config.json"]
