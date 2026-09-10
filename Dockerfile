FROM python:3.10-slim

# Install system dependencies for Kinect v1 USB driver
RUN apt-get update && apt-get install -y --no-install-recommends \
    libfreenect-dev \
    freenect \
    curl \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python packages
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download default MediaPipe pose model
RUN curl -L "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task" \
    -o pose_landmarker_lite.task

COPY . .

EXPOSE 8765

# Default to simulation mode; override in docker run or docker-compose
ENTRYPOINT ["python3", "kinect_server.py"]
CMD ["--simulate"]
