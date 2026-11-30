from secrets import compare_digest

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings

bearer = HTTPBearer(auto_error=False)


def access_required() -> bool:
    return settings.api_auth_required or settings.app_env != "development" or bool(settings.api_access_token)


def require_access(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    if not access_required():
        return
    expected = settings.api_access_token
    if len(expected) < 32:
        raise HTTPException(status_code=503, detail="Acceso del servidor pendiente de configurar")
    if credentials is None or not compare_digest(credentials.credentials.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Clave de acceso requerida o inválida",
                            headers={"WWW-Authenticate": "Bearer"})
