from pathlib import Path
import secrets
import uvicorn
from dotenv import dotenv_values

if __name__ == "__main__":
    root = Path(__file__).parent
    config = root / ".env"
    if not config.exists():
        config.write_text("ADMIN_KEY=" + secrets.token_urlsafe(24) +
                          "\nINGEST_KEY=" + secrets.token_urlsafe(24) +
                          "\nBOT_TOKEN=\nSOURCE_TOKEN=\nSOURCE_URL=\n", encoding="utf-8")
    print("Admin key:", dotenv_values(config).get("ADMIN_KEY") or "see below")
    print("API docs: http://127.0.0.1:8000/api/docs")
    uvicorn.run("backend.app:app", host="127.0.0.1", port=8000, root_path="/api")
