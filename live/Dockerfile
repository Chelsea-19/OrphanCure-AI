FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/srv STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
WORKDIR /srv
RUN pip install --no-cache-dir streamlit==1.68.0 google-genai==3.11.1 google-cloud-firestore==2.21.0 requests && useradd -m reviewer
COPY evidence_review/*.py evidence_review/
COPY live/*.py live/cases.json live/
USER reviewer
CMD ["sh","-c","exec streamlit run live/main.py --server.headless=true --server.address=0.0.0.0 --client.showErrorDetails=none --server.port=${PORT:-8080}"]
