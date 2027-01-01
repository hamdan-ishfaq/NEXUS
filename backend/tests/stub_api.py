"""The API with only the model stubbed, for one-process demo mode:
uvicorn stub_api:app"""
import stub_model

stub_model.install()

from src.main import app  # noqa: E402,F401  (after the model is stubbed)
