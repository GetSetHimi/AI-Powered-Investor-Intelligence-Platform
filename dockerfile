# Use a lightweight Python image for the runtime
FROM python:3.12-slim

# Set the working directory inside the container
WORKDIR /app

RUN pip install uv

COPY requirements.txt ./

RUN uv pip install --system -r requirements.txt

RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*

# Copy application code into the container
COPY . /app
RUN mkdir /models && chown 10001:10001 /models
USER 10001:10001

# Expose the port the app will run on
EXPOSE 8000

# Use uvicorn to run the FastAPI app defined in app.py
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]