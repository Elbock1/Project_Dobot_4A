"""Aucun test ne doit piloter le vrai bras, même s'il est branché."""
import os

os.environ["MOCK_ROBOT"] = "true"
os.environ["SIMULATION_ROBOT"] = "true"
