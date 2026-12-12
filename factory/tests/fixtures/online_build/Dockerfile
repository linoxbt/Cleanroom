FROM python:3.12-slim
WORKDIR /app
COPY app.py .
# Deliberately online-only build (acceptance A9): fails with no network.
RUN python -c "import urllib.request; urllib.request.urlopen('https://pypi.org/simple/', timeout=10)"
EXPOSE 8000
CMD ["python", "-u", "app.py"]
