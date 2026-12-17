FROM node:22-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV CADASTRAL_PYTHON_BIN=/usr/bin/python3

# Install Python 3, Tesseract OCR (+ English traineddata), and OpenCV/PyMuPDF runtime libraries
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    tesseract-ocr \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies into /usr/bin/python3 and verify all imports + Tesseract binary + eng data
COPY requirements.txt ./requirements.txt
RUN /usr/bin/python3 -m pip install --no-cache-dir --break-system-packages -r requirements.txt \
    && /usr/bin/python3 -c "import fitz, pymupdf, cv2, PIL, numpy, shapely, pdfplumber, pytesseract; print('PyMuPDF:', fitz.__version__); print('OpenCV:', cv2.__version__); print('Tesseract via pytesseract:', pytesseract.get_tesseract_version())" \
    && tesseract --version \
    && tesseract --list-langs | grep -q "eng"

# Install Node dependencies using lockfile
COPY package.json package-lock.json ./
RUN npm ci

# Copy application source (secrets/node_modules excluded via .dockerignore)
COPY . .
RUN npm run build

EXPOSE 10000

CMD ["npm", "start"]
