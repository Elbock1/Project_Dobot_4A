"""
app/gestures/__init__.py
Paquet de reconnaissance et pilotage gestuel (MediaPipe).
"""

from app.gestures.detecteur_gestes import (
    DetecteurGestes,
    obtenir_detecteur_gestes,
    generer_flux_gestes,
    analyser_geste,
)
