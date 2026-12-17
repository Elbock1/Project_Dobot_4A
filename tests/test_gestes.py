"""
tests/test_gestes.py
Tests unitaires du module de détection gestuelle (app/gestures/detecteur_gestes.py).
"""

from types import SimpleNamespace
import numpy as np

from app.gestures.detecteur_gestes import (
    DetecteurGestes,
    analyser_geste,
    JOG_ARRET,
    JOG_J1_PLUS,
    JOG_J1_MOINS,
    JOG_J2_PLUS,
    JOG_J2_MOINS,
    JOG_J3_PLUS,
    JOG_J3_MOINS,
    CMD_FERMER_PINCE,
    CMD_OUVRIR_PINCE,
    CMD_DESACTIVER_PINCE,
)
from app.robot.controleur import ControleurDobot


def _creer_main_base():
    """Crée 21 points MediaPipe neutres (poing fermé centré au poignet)."""
    pts = [SimpleNamespace(x=0.5, y=0.7) for _ in range(21)]
    # Articulations proximales
    pts[3] = SimpleNamespace(x=0.48, y=0.65)
    pts[4] = SimpleNamespace(x=0.48, y=0.66)   # Pouce replié
    pts[5] = SimpleNamespace(x=0.52, y=0.62)
    pts[6] = SimpleNamespace(x=0.53, y=0.64)
    pts[8] = SimpleNamespace(x=0.52, y=0.67)   # Index replié
    pts[9] = SimpleNamespace(x=0.52, y=0.65)
    pts[10] = SimpleNamespace(x=0.53, y=0.67)
    pts[12] = SimpleNamespace(x=0.52, y=0.69)  # Majeur replié
    pts[13] = SimpleNamespace(x=0.52, y=0.68)
    pts[14] = SimpleNamespace(x=0.53, y=0.70)
    pts[16] = SimpleNamespace(x=0.52, y=0.71)  # Annulaire replié
    pts[17] = SimpleNamespace(x=0.52, y=0.71)
    pts[18] = SimpleNamespace(x=0.53, y=0.73)
    pts[20] = SimpleNamespace(x=0.52, y=0.73)  # Auriculaire replié
    return pts


def test_analyser_geste_pistolet():
    pts = _creer_main_base()
    # Pouce levé + index tendu horizontalement
    pts[4] = SimpleNamespace(x=0.50, y=0.55)
    pts[8] = SimpleNamespace(x=0.80, y=0.62)

    cmd_droite, lib_droite = analyser_geste(pts, "Left")
    assert cmd_droite == JOG_J1_PLUS
    assert "J1+" in lib_droite

    cmd_gauche, lib_gauche = analyser_geste(pts, "Right")
    assert cmd_gauche == JOG_J1_MOINS
    assert "J1-" in lib_gauche


def test_analyser_geste_j2_et_j3():
    # Deux doigts horizontaux + pouce levé -> J2
    pts_j2 = _creer_main_base()
    pts_j2[4] = SimpleNamespace(x=0.50, y=0.55)
    pts_j2[8] = SimpleNamespace(x=0.80, y=0.62)
    pts_j2[12] = SimpleNamespace(x=0.80, y=0.65)

    assert analyser_geste(pts_j2, "Left")[0] == JOG_J2_PLUS
    assert analyser_geste(pts_j2, "Right")[0] == JOG_J2_MOINS

    # Quatre doigts horizontaux sans pouce levé -> J3
    pts_j3 = _creer_main_base()
    pts_j3[8] = SimpleNamespace(x=0.80, y=0.62)
    pts_j3[12] = SimpleNamespace(x=0.80, y=0.65)
    pts_j3[16] = SimpleNamespace(x=0.80, y=0.68)
    pts_j3[20] = SimpleNamespace(x=0.80, y=0.71)

    assert analyser_geste(pts_j3, "Left")[0] == JOG_J3_PLUS
    assert analyser_geste(pts_j3, "Right")[0] == JOG_J3_MOINS


def test_analyser_geste_pince_et_arret():
    # Rock & Roll : index et auriculaire tendus
    pts_pince = _creer_main_base()
    pts_pince[8] = SimpleNamespace(x=0.52, y=0.40)
    pts_pince[20] = SimpleNamespace(x=0.52, y=0.45)

    assert analyser_geste(pts_pince, "Left")[0] == CMD_FERMER_PINCE
    assert analyser_geste(pts_pince, "Right")[0] == CMD_OUVRIR_PINCE

    # Auriculaire court (ratio ~1.08) doit quand même activer le signe Rock & Roll
    pts_pince_court = _creer_main_base()
    pts_pince_court[8] = SimpleNamespace(x=0.52, y=0.40)
    pts_pince_court[18] = SimpleNamespace(x=0.54, y=0.66)
    pts_pince_court[20] = SimpleNamespace(x=0.55, y=0.62)
    assert analyser_geste(pts_pince_court, "Left")[0] == CMD_FERMER_PINCE

    # Main ouverte verticale (4 doigts levés) -> Désactiver la pince
    pts_ouverte = _creer_main_base()
    pts_ouverte[8] = SimpleNamespace(x=0.52, y=0.40)
    pts_ouverte[12] = SimpleNamespace(x=0.52, y=0.40)
    pts_ouverte[16] = SimpleNamespace(x=0.52, y=0.42)
    pts_ouverte[20] = SimpleNamespace(x=0.52, y=0.45)
    assert analyser_geste(pts_ouverte, "Left")[0] == CMD_DESACTIVER_PINCE

    # Poing fermé -> Arrêt
    pts_poing = _creer_main_base()
    assert analyser_geste(pts_poing, "Left")[0] == JOG_ARRET


def test_detecteur_gestes_pilotage_simulation():
    controleur = ControleurDobot(simulation=True)
    controleur.initialiser()
    detecteur = DetecteurGestes()
    assert detecteur.pilotage_actif is False
    detecteur.basculer_pilotage(True)

    # Démarrage JOG via geste J1+
    detecteur._appliquer_commande_robot(JOG_J1_PLUS, controleur)
    assert controleur.obtenir_statut()["jog_actif"] is True

    # Maintien -> battement JOG
    detecteur._appliquer_commande_robot(JOG_J1_PLUS, controleur)
    assert controleur.obtenir_statut()["jog_actif"] is True

    # Passage en mode pause coupe le JOG
    etat = detecteur.basculer_pilotage(False, controleur=controleur)
    assert etat is False
    assert controleur.obtenir_statut()["jog_actif"] is False

    # Réactivation + pince
    detecteur.basculer_pilotage(True, controleur=controleur)
    detecteur._appliquer_commande_robot(CMD_FERMER_PINCE, controleur)
    assert controleur.obtenir_statut()["pince"] is True

    detecteur._appliquer_commande_robot(CMD_OUVRIR_PINCE, controleur)
    assert controleur.obtenir_statut()["pince"] is False
    assert controleur.obtenir_statut()["pince_etat"] == "ouverte"

    detecteur._appliquer_commande_robot(CMD_DESACTIVER_PINCE, controleur)
    assert controleur.obtenir_statut()["pince"] is False
    assert controleur.obtenir_statut()["pince_etat"] == "desactivee"
    assert controleur.appareil.pince_alimentee is False


def test_detecteur_gestes_traiter_image_vide():
    detecteur = DetecteurGestes()
    image_noire = np.zeros((480, 640, 3), dtype=np.uint8)
    image_annotee, libelle, cmd = detecteur.traiter_image(image_noire, envoyer_au_dobot=False)

    assert image_annotee.shape == (480, 640, 3)
    assert cmd == JOG_ARRET
    assert "ARRET" in libelle


def test_detecteur_gestes_reprise_apres_recalage_ou_watchdog():
    controleur = ControleurDobot(simulation=True)
    controleur.initialiser()
    detecteur = DetecteurGestes()
    detecteur.basculer_pilotage(True)

    # 1. Pendant le recalage (occupe=True), demarrer_jog échoue -> doit réessayer ensuite
    controleur.occupe = True
    detecteur._appliquer_commande_robot(JOG_J1_PLUS, controleur)
    assert controleur.obtenir_statut()["jog_actif"] is False

    controleur.occupe = False
    detecteur._appliquer_commande_robot(JOG_J1_PLUS, controleur)
    assert controleur.obtenir_statut()["jog_actif"] is True

    # 2. Si le watchdog coupe jog_actif, le geste maintenu doit relancer le JOG
    controleur.jog_actif = False
    detecteur._appliquer_commande_robot(JOG_J1_PLUS, controleur)
    assert controleur.obtenir_statut()["jog_actif"] is True
