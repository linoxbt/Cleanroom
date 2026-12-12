FROM python:3.12-slim
WORKDIR /app
COPY app.py .
EXPOSE 8000
# Deliberately online-only start (acceptance A9): needs the network before it listens.
CMD ["sh", "-c", "python -c \"import urllib.request; urllib.request.urlopen('https://pypi.org/simple/', timeout=5)\" && python -u app.py"]
