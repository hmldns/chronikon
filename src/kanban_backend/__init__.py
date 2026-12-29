"""FastAPI + Motor read-only HTTP for the dashboard."""
from .main import app, create_app

__all__ = ["app", "create_app"]
