#!/bin/sh

set -eu

python -c "import cv2, numpy; print('[DOCKER_TEST] NumPy=' + numpy.__version__ + ' OpenCV=' + cv2.__version__)"

exec python -m app.worker_test
