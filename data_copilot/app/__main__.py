"""Run the dev server with HOST/PORT from .env:  python -m app"""
import uvicorn

from .config import get_settings

if __name__ == "__main__":
    s = get_settings()
    print(f"Data Copilot → http://localhost:{s.port}  (brain: {s.brain_provider})")
    uvicorn.run("app.main:app", host=s.host, port=s.port, reload=True)
