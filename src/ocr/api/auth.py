from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ocr.config.settings import settings

_bearer = HTTPBearer()


def require_api_key(credentials: HTTPAuthorizationCredentials = Security(_bearer)) -> None:
    if credentials.credentials != settings.API_KEY:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
   