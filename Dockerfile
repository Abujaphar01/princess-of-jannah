# Dockerfile for Princess of Jannah 24/7 Cloud Production Engine
FROM python:3.11-slim

# Install system dependencies (FFmpeg for video mastering, DejaVu TrueType fonts for Hausa Studio Frame, curl, git, Node.js 22 LTS)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-dejavu-core \
    curl \
    git \
    ca-certificates \
    gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python requirements (always upgrade yt-dlp to latest for YouTube cloud compatibility)
COPY requirements.txt /app/
RUN pip install --no-cache-dir -U pip yt-dlp && pip install --no-cache-dir -r requirements.txt

# Install Node.js dependencies for Baileys WhatsApp Bot
COPY package.json package-lock.json* /app/
RUN npm install --production

# Copy application files
COPY . /app

# Normalize line endings and make entrypoint executable
RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh

EXPOSE 10000

CMD ["/app/entrypoint.sh"]
