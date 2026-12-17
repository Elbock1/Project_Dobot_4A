"""
app/gestures/detecteur_gestes.py
Module de détection et de pilotage gestuel par MediaPipe (HandLandmarker) en français.
Intégré à ServiceCamera (flux partagé) et ControleurDobot (matériel ou simulation).
"""

import math
import threading
import time
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, Generator

import cv2

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
except ImportError:
    mp = None
    mp_python = None
    mp_vision = None

from app.vision.camera import ServiceCamera


# --- Chemin du modèle MediaPipe ---
RACINE_PROJET = Path(__file__).resolve().parent.parent.parent
CHEMIN_MODELE_DEFAUT = RACINE_PROJET / "models" / "hand_landmarker.task"

# --- Codes de commandes gestuelles (Articulations Dobot & Pince) ---
JOG_ARRET = 0
JOG_J1_PLUS = 1     # Rotation base gauche
JOG_J1_MOINS = 2    # Rotation base droite
JOG_J2_PLUS = 3     # Bras arrière vers l'avant/bas
JOG_J2_MOINS = 4    # Bras arrière vers l'arrière/haut
JOG_J3_PLUS = 5     # Avant-bras vers le bas
JOG_J3_MOINS = 6    # Avant-bras vers le haut

CMD_FERMER_PINCE = 7
CMD_OUVRIR_PINCE = 8
CMD_DESACTIVER_PINCE = 9

# Alias rétrocompatibilité anglais
JOG_STOP = JOG_ARRET
JOG_J1_MINUS = JOG_J1_MOINS
JOG_J2_MINUS = JOG_J2_MOINS
JOG_J3_MINUS = JOG_J3_MOINS
CMD_GRIPPER_CLOSE = CMD_FERMER_PINCE
CMD_GRIPPER_OPEN = CMD_OUVRIR_PINCE
CMD_GRIPPER_DISABLE = CMD_DESACTIVER_PINCE

CORRESPONDANCE_JOG: Dict[int, Tuple[str, int]] = {
    JOG_J1_PLUS: ("J1", 1),
    JOG_J1_MOINS: ("J1", -1),
    JOG_J2_PLUS: ("J2", 1),
    JOG_J2_MOINS: ("J2", -1),
    JOG_J3_PLUS: ("J3", 1),
    JOG_J3_MOINS: ("J3", -1),
}

# Squelette de la main (21 points MediaPipe) pour l'affichage
CONNEXIONS_MAIN = [
    (0, 1), (1, 2), (2, 3), (3, 4),          # Pouce
    (0, 5), (5, 6), (6, 7), (7, 8),          # Index
    (5, 9), (9, 10), (10, 11), (11, 12),     # Majeur
    (9, 13), (13, 14), (14, 15), (15, 16),   # Annulaire
    (13, 17), (17, 18), (18, 19), (19, 20),  # Auriculaire
    (0, 17),                                 # Paume
]


def distance_2d(p1, p2) -> float:
    """Calcule la distance euclidienne 2D entre deux points MediaPipe."""
    return math.hypot(p1.x - p2.x, p1.y - p2.y)


def analyser_geste(points_main, etiquette_cote: str) -> Tuple[int, str]:
    """
    Analyse les 21 points clés MediaPipe et déduit l'action articulaire ou effecteur Dobot :
    - Pistolet main droite (pouce haut + index horizontal)        -> J1+ (Base Gauche)
    - Pistolet main gauche (pouce haut + index horizontal)        -> J1- (Base Droite)
    - 2 doigts horizontaux + pouce haut (index + majeur)          -> J2 (Bras Avant/Arrière)
    - 4 doigts horizontaux (pouce replié)                         -> J3 (Avant-bras Bas/Haut)
    - Rock and roll (index + auriculaire tendus) main droite      -> Fermer la pince
    - Rock and roll (index + auriculaire tendus) main gauche      -> Ouvrir la pince
    - Main ouverte verticale (4/5 doigts levés)                   -> Désactiver la pince
    - Poing fermé ou tout autre geste                             -> JOG_ARRET (Arrêt)
    """
    # Correction miroir (image retournée horizontalement)
    est_main_droite = (etiquette_cote == "Left")
    est_main_gauche = (etiquette_cote == "Right")

    poignet = points_main[0]

    # Extension des doigts par rapport au poignet
    index_tendu = distance_2d(points_main[8], poignet) > distance_2d(points_main[6], poignet) * 1.15
    majeur_tendu = distance_2d(points_main[12], poignet) > distance_2d(points_main[10], poignet) * 1.15
    annulaire_tendu = distance_2d(points_main[16], poignet) > distance_2d(points_main[14], poignet) * 1.15
    auriculaire_tendu = distance_2d(points_main[20], poignet) > distance_2d(points_main[18], poignet) * 1.05

    autres_plies_j1 = not majeur_tendu and not annulaire_tendu and not auriculaire_tendu
    autres_plies_j2 = not annulaire_tendu and not auriculaire_tendu

    # Pouce levé
    pouce_leve = points_main[4].y < points_main[3].y - 0.025

    # Doigts horizontaux (delta X > delta Y * 1.15)
    def est_horizontal(bout_idx: int, base_idx: int, tendu: bool) -> bool:
        dx = abs(points_main[bout_idx].x - points_main[base_idx].x)
        dy = abs(points_main[bout_idx].y - points_main[base_idx].y)
        return tendu and (dx > dy * 1.15)

    index_horizontal = est_horizontal(8, 5, index_tendu)
    majeur_horizontal = est_horizontal(12, 9, majeur_tendu)
    annulaire_horizontal = est_horizontal(16, 13, annulaire_tendu)
    auriculaire_horizontal = est_horizontal(20, 17, auriculaire_tendu)

    def est_vertical_haut(bout_idx: int, base_idx: int, tendu: bool) -> bool:
        dx = abs(points_main[bout_idx].x - points_main[base_idx].x)
        dy = points_main[base_idx].y - points_main[bout_idx].y
        return tendu and (dy > dx * 1.15)

    geste_base = index_horizontal and pouce_leve and autres_plies_j1
    geste_j2 = index_horizontal and majeur_horizontal and pouce_leve and autres_plies_j2
    geste_j3 = (
        index_horizontal and majeur_horizontal and
        annulaire_horizontal and auriculaire_horizontal and not pouce_leve
    )
    geste_pince = index_tendu and not majeur_tendu and not annulaire_tendu and auriculaire_tendu
    geste_desactiver_pince = (
        est_vertical_haut(8, 5, index_tendu)
        and est_vertical_haut(12, 9, majeur_tendu)
        and est_vertical_haut(16, 13, annulaire_tendu)
        and est_vertical_haut(20, 17, auriculaire_tendu)
    )

    if geste_base and est_main_droite:
        return JOG_J1_PLUS, "GAUCHE (Main Droite - J1+)"
    if geste_base and est_main_gauche:
        return JOG_J1_MOINS, "DROITE (Main Gauche - J1-)"

    if geste_j2 and est_main_droite:
        return JOG_J2_PLUS, "BRAS AVANT (Main Droite - J2+)"
    if geste_j2 and est_main_gauche:
        return JOG_J2_MOINS, "BRAS ARRIERE (Main Gauche - J2-)"

    if geste_j3 and est_main_droite:
        return JOG_J3_PLUS, "AVANT-BRAS BAS (Main Droite - J3+)"
    if geste_j3 and est_main_gauche:
        return JOG_J3_MOINS, "AVANT-BRAS HAUT (Main Gauche - J3-)"

    if geste_pince and est_main_droite:
        return CMD_FERMER_PINCE, "PINCE FERMEE (Rock & Roll - Main Droite)"
    if geste_pince and est_main_gauche:
        return CMD_OUVRIR_PINCE, "PINCE OUVERTE (Rock & Roll - Main Gauche)"
    if geste_desactiver_pince:
        return CMD_DESACTIVER_PINCE, "PINCE DESACTIVEE (Main ouverte)"

    return JOG_ARRET, "ARRET"


class DetecteurGestes:
    """
    Service de détection gestuelle thread-safe pilotant ControleurDobot.
    """

    def __init__(self, chemin_modele: Optional[Path] = None):
        self.chemin_modele = Path(chemin_modele) if chemin_modele else CHEMIN_MODELE_DEFAUT
        self._detecteur_mp = None
        self._verrou = threading.Lock()
        self._verrou_mp = threading.Lock()
        self.pilotage_actif = False   # à activer explicitement depuis la page
        self.derniere_commande = JOG_ARRET
        self.libelle_courant = "ARRET (Aucune main)"

    def obtenir_detecteur_mp(self):
        """Initialise le détecteur MediaPipe HandLandmarker de manière paresseuse."""
        if mp is None or mp_python is None or mp_vision is None:
            raise RuntimeError("La bibliothèque mediapipe n'est pas installée.")
        if not self.chemin_modele.exists():
            raise FileNotFoundError(f"Modèle MediaPipe introuvable : {self.chemin_modele}")

        if self._detecteur_mp is None:
            options_base = mp_python.BaseOptions(model_asset_path=str(self.chemin_modele))
            options = mp_vision.HandLandmarkerOptions(
                base_options=options_base,
                num_hands=1,
                min_hand_detection_confidence=0.6,
                min_tracking_confidence=0.6,
            )
            self._detecteur_mp = mp_vision.HandLandmarker.create_from_options(options)
        return self._detecteur_mp

    def basculer_pilotage(self, actif: Optional[bool] = None, controleur=None) -> bool:
        """Active ou désactive le pilotage effectif des moteurs par les gestes."""
        with self._verrou:
            if actif is not None:
                self.pilotage_actif = bool(actif)
            else:
                self.pilotage_actif = not self.pilotage_actif
            etat = self.pilotage_actif
            if etat:
                # Force la réévaluation immédiate du geste courant dès l'activation
                self.derniere_commande = JOG_ARRET

        if not etat:
            self.arreter_robot(controleur)
        return etat

    toggle_gesture_control = basculer_pilotage

    def obtenir_statut(self) -> Dict[str, Any]:
        """Renvoie le statut actuel pour l'API web (français et anglais)."""
        with self._verrou:
            return {
                "actif": self.pilotage_actif,
                "enabled": self.pilotage_actif,
                "libelle": self.libelle_courant,
                "label": self.libelle_courant,
                "commande": self.derniere_commande,
                "cmd": self.derniere_commande,
            }

    get_gesture_status = obtenir_statut

    def arreter_robot(self, controleur=None) -> None:
        """Stoppe immédiatement tout mouvement Dobot issu du suivi gestuel."""
        with self._verrou:
            etait_jog = self.derniere_commande in CORRESPONDANCE_JOG
            self.derniere_commande = JOG_ARRET
            self.libelle_courant = "ARRET"

        if controleur is not None and etait_jog:
            try:
                controleur.arreter_jog()
            except Exception:
                pass

    def _appliquer_commande_robot(self, commande_courante: int, controleur) -> None:
        """Transmet l'état gestuel au ControleurDobot sans saturer le bus."""
        if controleur is None:
            return

        if self.pilotage_actif:
            if commande_courante in CORRESPONDANCE_JOG:
                axe, direction = CORRESPONDANCE_JOG[commande_courante]
                jog_en_cours = getattr(controleur, "jog_actif", False)
                if commande_courante != self.derniere_commande or not jog_en_cours:
                    res = controleur.demarrer_jog(axe, direction)
                    if not isinstance(res, dict) or res.get("ok", True):
                        self.derniere_commande = commande_courante
                    else:
                        self.derniere_commande = JOG_ARRET
                else:
                    # Rafraîchit le battement JOG pour éviter l'expiration du chien de garde
                    controleur.battement_jog()
            elif commande_courante != self.derniere_commande:
                if commande_courante == JOG_ARRET:
                    if self.derniere_commande in CORRESPONDANCE_JOG or getattr(controleur, "jog_actif", False):
                        controleur.arreter_jog()
                    self.derniere_commande = JOG_ARRET
                elif commande_courante == CMD_FERMER_PINCE:
                    if self.derniere_commande in CORRESPONDANCE_JOG or getattr(controleur, "jog_actif", False):
                        controleur.arreter_jog()
                    res = controleur.regler_effecteur("pince", "fermer")
                    if not isinstance(res, dict) or res.get("ok", True):
                        self.derniere_commande = commande_courante
                elif commande_courante == CMD_OUVRIR_PINCE:
                    if self.derniere_commande in CORRESPONDANCE_JOG or getattr(controleur, "jog_actif", False):
                        controleur.arreter_jog()
                    res = controleur.regler_effecteur("pince", "ouvrir")
                    if not isinstance(res, dict) or res.get("ok", True):
                        self.derniere_commande = commande_courante
                elif commande_courante == CMD_DESACTIVER_PINCE:
                    if self.derniere_commande in CORRESPONDANCE_JOG or getattr(controleur, "jog_actif", False):
                        controleur.arreter_jog()
                    res = controleur.regler_effecteur("pince", "desactiver")
                    if not isinstance(res, dict) or res.get("ok", True):
                        self.derniere_commande = commande_courante
        else:
            if self.derniere_commande != JOG_ARRET:
                if self.derniere_commande in CORRESPONDANCE_JOG or getattr(controleur, "jog_actif", False):
                    controleur.arreter_jog()
                self.derniere_commande = JOG_ARRET

    def traiter_image(self, image_bgr, controleur=None, envoyer_au_dobot: bool = True):
        """
        Traite une image BGR (webcam ou mire) :
        1. Effet miroir pour un retour intuitif
        2. Détection MediaPipe (21 points clés)
        3. Tracé du squelette et des points
        4. Décision du geste
        5. Transmission de la commande à ControleurDobot si activé
        """
        image = cv2.flip(image_bgr, 1)
        hauteur, largeur, _ = image.shape

        commande_courante = JOG_ARRET
        libelle = "ARRET (Aucune main)"

        try:
            detecteur = self.obtenir_detecteur_mp()
            image_rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            image_mp = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_rgb)
            with self._verrou_mp:
                resultat_detection = detecteur.detect(image_mp)

            if resultat_detection.hand_landmarks:
                points_main = resultat_detection.hand_landmarks[0]
                etiquette_cote = resultat_detection.handedness[0][0].category_name
                commande_courante, libelle = analyser_geste(points_main, etiquette_cote)

                # Dessiner le squelette de la main (lignes orange)
                for p1, p2 in CONNEXIONS_MAIN:
                    pt1 = (int(points_main[p1].x * largeur), int(points_main[p1].y * hauteur))
                    pt2 = (int(points_main[p2].x * largeur), int(points_main[p2].y * hauteur))
                    cv2.line(image, pt1, pt2, (0, 102, 255), 2)

                # Dessiner les 21 points clés (cercles verts)
                for pt in points_main:
                    cx, cy = int(pt.x * largeur), int(pt.y * hauteur)
                    cv2.circle(image, (cx, cy), 5, (0, 255, 0), -1)
        except Exception as e:
            libelle = f"Modele gestuel indisponible : {e}"

        with self._verrou:
            self.libelle_courant = libelle
            if envoyer_au_dobot:
                try:
                    self._appliquer_commande_robot(commande_courante, controleur)
                except Exception as e:
                    print(f"[DetecteurGestes] Erreur application commande robot : {e}")
            pilotage_en_cours = self.pilotage_actif

        # Incrustation du bandeau d'état en haut de l'image
        if not pilotage_en_cours:
            texte_badge = f"[PILOTAGE EN PAUSE] {libelle}"
            couleur_texte = (0, 165, 255)   # Orange
        elif commande_courante == JOG_ARRET:
            texte_badge = libelle
            couleur_texte = (0, 0, 255)     # Rouge
        else:
            texte_badge = f"> {libelle}"
            couleur_texte = (0, 255, 0)     # Vert

        cv2.rectangle(image, (0, 0), (largeur, 50), (20, 20, 20), -1)
        cv2.putText(image, texte_badge, (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.7, couleur_texte, 2)

        return image, libelle, commande_courante

    traiter_frame = traiter_image


# Singleton partagé entre le flux vidéo et l'API HTTP
_instance_detecteur: Optional[DetecteurGestes] = None
_verrou_singleton = threading.Lock()


def obtenir_detecteur_gestes() -> DetecteurGestes:
    """Retourne l'instance partagée de DetecteurGestes."""
    global _instance_detecteur
    with _verrou_singleton:
        if _instance_detecteur is None:
            _instance_detecteur = DetecteurGestes()
        return _instance_detecteur


def generer_flux_gestes(controleur=None) -> Generator[bytes, None, None]:
    """Générateur HTTP multipart MJPEG avec détection gestuelle MediaPipe en temps réel."""
    service_camera = ServiceCamera()
    service_camera.acquerir_flux()
    detecteur = obtenir_detecteur_gestes()

    try:
        while True:
            image = service_camera.obtenir_derniere_image()
            if image is not None:
                image_annotee, _, _ = detecteur.traiter_image(
                    image,
                    controleur=controleur,
                    envoyer_au_dobot=(controleur is not None)
                )
                succes, tampon = cv2.imencode('.jpg', image_annotee, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if succes:
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + tampon.tobytes() + b'\r\n')
            time.sleep(0.04)  # ~25 FPS
    finally:
        detecteur.arreter_robot(controleur)
        service_camera.liberer_flux()
