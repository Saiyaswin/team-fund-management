"""Default ASGI entry point."""
from app.factory import Health, create_app

app = create_app()
