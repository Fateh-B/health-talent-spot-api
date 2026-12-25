FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then PIP_CERT=/run/secrets/proxy_ca pip install --no-cache-dir -r requirements.txt; else pip install --no-cache-dir -r requirements.txt; fi
RUN useradd --create-home --uid 10001 app
COPY --chown=app:app main.py antivirus.py locations.py catalog.py matching.py medhire_v3.py v3_models.py email_delivery.py loyalty.py cv_pdf.py geography.json ./
COPY --chown=app:app scripts ./scripts
USER app
EXPOSE 3100
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "3100", "--no-proxy-headers"]
