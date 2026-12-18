"""Local read-only sample backend. Run with python source.py."""
import uvicorn
from fastapi import FastAPI, Header, HTTPException

app = FastAPI(title="Sample event source")


@app.get("/logs")
def logs(cursor: str = "", authorization: str = Header("")):
    if authorization != "Bearer sample-local":
        raise HTTPException(401)
    items = [{"id": "test-sub", "kind": "subscription.created", "message": "Demo Plus · 30 дней"}]
    items.extend({"id": f"test-{n}", "kind": "connection.error", "message": f"Тайм-аут NL-02 · {n}"}
                 for n in range(1, 4))
    return {"events": items[int(cursor or 0):], "cursor": str(len(items))}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8010)
