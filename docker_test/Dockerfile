FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.21 /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./

RUN uv sync --no-dev

# Le processeur ancien de dev8 ne supporte pas la baseline X86_V2
# utilisée par les versions récentes de NumPy.
RUN uv pip install \
    --python /app/.venv/bin/python \
    --reinstall \
    --no-cache \
    "numpy==1.26.4" \
    "opencv-python-headless==4.10.0.84"

RUN uv pip install \
    --python /app/.venv/bin/python \
    --no-cache \
    "pillow>=10.0.0"

COPY src/ ./src/
COPY app/ ./app/
COPY docker_test/entrypoint.sh ./entrypoint-test.sh
RUN chmod +x ./entrypoint-test.sh

ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH="/app/src"

RUN /app/.venv/bin/python - <<'PY'
from importlib.metadata import version

numpy_version = version("numpy")
opencv_version = version("opencv-python-headless")
pillow_version = version("pillow")

print("NumPy final :", numpy_version)
print("OpenCV final :", opencv_version)
print("Pillow final :", pillow_version)

assert numpy_version == "1.26.4", (
    f"Version NumPy incorrecte : {numpy_version}"
)
assert opencv_version == "4.10.0.84", (
    f"Version OpenCV incorrecte : {opencv_version}"
)

import numpy
import cv2
from PIL import __version__ as pillow_import_version

print("Import NumPy OK :", numpy.__version__)
print("Import OpenCV OK :", cv2.__version__)
print("Import Pillow OK :", pillow_import_version)
PY

ENTRYPOINT ["./entrypoint-test.sh"]
