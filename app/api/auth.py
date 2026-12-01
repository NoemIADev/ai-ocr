import secrets
from typing import Annotated

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config.settings import settings

_bearer = HTTPBearer(auto_error=False)

# TODO: prévoir une rotation des clés et, si plusieurs clients utilisent l'API,
# associer chaque clé à un site afin de contrôler l'accès à ses fichiers S3.

def require_api_key(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
) -> None:
    if credentials is None or not secrets.compare_digest(credentials.credentials, settings.API_KEY):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
