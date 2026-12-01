#!/bin/sh

if [ "$APP_ENV" = "dev" ]; then
    exec uvicorn app.main:app --host 0.0.0.0 --port 8100 --reload
else
    exec uvicorn app.main:app --host 0.0.0.0 --port 8100
fi
