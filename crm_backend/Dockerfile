# Use a slim python image to reduce surface area
FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/tmp/huggingface \
    # This image is what a deployment runs, so it says which posture it is. The
    # setting defaults to production now, and naming it here means a change to
    # that default cannot quietly change what this image serves.
    ENVIRONMENT=production

WORKDIR /code

# 1. Install system dependencies
# postgresql-client is for the suite, not the app: the schema tests dump the
# database with pg_dump and fail without it rather than skipping.
# The pango and harfbuzz libraries are for WeasyPrint, which renders an issued
# invoice to PDF. Debian slim carries none of them: without them the import
# fails at run time, not at build time, so the CI job that builds this image and
# renders a sample invoice is what keeps this honest.
# fonts-dejavu-core is not optional: a PDF with no font renders every glyph as a
# box, and it looks like a code bug rather than a missing package.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    postgresql-client \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz-subset0 \
    libffi8 \
    fonts-dejavu-core \
    gosu \
    && rm -rf /var/lib/apt/lists/*

# 2. Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --timeout=100 -r requirements.txt

# 3. Setup Entrypoint (The Traffic Controller)
COPY entrypoint.sh .

# CRITICAL FIX FOR WINDOWS USERS:
# This removes Windows-style line endings (\r) so the script runs on Linux
RUN sed -i 's/\r$//' /code/entrypoint.sh

# 4. Copy application code
COPY . /code

# Make the entrypoint executable *after* the copy. Doing it before meant
# `COPY . /code` put the non-executable file from the build context back over
# it, and the container then failed at start with "permission denied" - which
# is exactly what the PDF job in CI caught the first time it ran.
RUN sed -i 's/\r$//' /code/entrypoint.sh && chmod +x /code/entrypoint.sh

# 5. Create non-root user for security
RUN groupadd -r appuser && useradd -r -g appuser -d /code -s /sbin/nologin appuser
RUN chown -R appuser:appuser /code
USER appuser

# 6. Define the entrypoint
# This script will wait for the DB, run migrations, then start the app
ENTRYPOINT ["/code/entrypoint.sh"]

# 7. Default Command (can be overridden by docker-compose for celery)
# --proxy-headers makes uvicorn believe X-Forwarded-For, and ONLY from a peer
# listed in FORWARDED_ALLOW_IPS. Without it the socket peer is the proxy and
# every per-IP counter in the product is one bucket for the whole world: twenty
# wrong passwords from one attacker lock sign-in for every workspace, which the
# red team proved end to end. Set FORWARDED_ALLOW_IPS to the proxy's own address
# in the deployment; never "*", which would let any peer claim any address.
# Left unset here on purpose, so a deployment that has not answered the question
# keeps the socket peer - wrong behind a proxy, but wrong in the safe direction.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]