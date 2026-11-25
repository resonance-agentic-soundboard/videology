import uvicorn

from videology_app.config import PORT
from videology_app.server import create_app

app = create_app()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)