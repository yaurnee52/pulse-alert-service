import secrets
from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .config import ADMIN

auth = HTTPBearer()

def permit(*keys):
    def check(credentials: HTTPAuthorizationCredentials = Security(auth)):
        if not any(secrets.compare_digest(credentials.credentials.encode(), k.encode()) for k in keys):
            raise HTTPException(403, "Неверный ключ")
    return Depends(check)


admin = [permit(ADMIN)]
