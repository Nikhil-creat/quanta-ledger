FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ledger.py .
USER nobody
CMD ["uvicorn","ledger:app","--host","0.0.0.0","--port","8000"]
