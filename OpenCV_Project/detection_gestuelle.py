import os
import math
import struct
import time
import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

import dobot_driver

# --- CONFIGURATION ---
MODEL_PATH = os.path.join(os.path.dirname(__file__), 'hand_landmarker.task')

# Commandes JOG (Articulations Dobot)
JOG_STOP = 0
JOG_J1_PLUS = 1   # Rotation base gauche
JOG_J1_MINUS = 2  # Rotation base droite
JOG_J2_PLUS = 3   # Bras arrière vers l'avant/bas
JOG_J2_MINUS = 4  # Bras arrière vers l'arrière/haut
JOG_J3_PLUS = 5   # Avant-bras vers le bas
JOG_J3_MINUS = 6  # Avant-bras vers le haut

CMD_MAPPING = {
    JOG_J1_PLUS:  ("J1", 1),
    JOG_J1_MINUS: ("J1", -1),
    JOG_J2_PLUS:  ("J2", 1),
    JOG_J2_MINUS: ("J2", -1),
    JOG_J3_PLUS:  ("J3", 1),
    JOG_J3_MINUS: ("J3", -1),
    JOG_STOP:     (None, 0)
}

# Squelette de la main pour l'affichage
HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),        # Pouce
    (0, 5), (5, 6), (6, 7), (7, 8),        # Index
    (5, 9), (9, 10), (10, 11), (11, 12),   # Majeur
    (9, 13), (13, 14), (14, 15), (15, 16), # Annulaire
    (13, 17), (17, 18), (18, 19), (19, 20),# Auriculaire
    (0, 17)                                # Paume
]

# Variables globales du module
_detector = None
_last_cmd = JOG_STOP
_current_label = "ARRET (Aucune main)"
gesture_control_enabled = True  # Activé par défaut, commutable via l'interface web


def get_detector():
    """Initialise le détecteur MediaPipe de manière paresseuse (lazy init)."""
    global _detector
    if _detector is None:
        base_options = python.BaseOptions(model_asset_path=MODEL_PATH)
        options = vision.HandLandmarkerOptions(
            base_options=base_options,
            num_hands=1,
            min_hand_detection_confidence=0.6,
            min_tracking_confidence=0.6
        )
        _detector = vision.HandLandmarker.create_from_options(options)
    return _detector


def distance(p1, p2):
    """Calcule la distance 2D entre deux points MediaPipe."""
    return math.hypot(p1.x - p2.x, p1.y - p2.y)


def analyser_geste(landmarks, handedness_label):
    """
    Analyse les 21 points MediaPipe et déduit l'action articulaire Dobot :
    - Pistolet main droite (pouce haut + index horizontal) -> J1+ (Base Gauche)
    - Pistolet main gauche (pouce haut + index horizontal) -> J1- (Base Droite)
    - 2 doigts horizontaux (index + majeur)                -> J2 (Bras Avant/Arrière)
    - 4 doigts horizontaux                                 -> J3 (Avant-bras Haut/Bas)
    - Poing fermé ou tout autre geste                      -> JOG_STOP (Arrêt)
    """
    # Correction miroir
    est_main_droite = (handedness_label == "Left")
    est_main_gauche = (handedness_label == "Right")

    poignet = landmarks[0]

    # Extension des doigts par rapport au poignet
    index_tendu = distance(landmarks[8], poignet) > distance(landmarks[6], poignet) * 1.2
    majeur_tendu = distance(landmarks[12], poignet) > distance(landmarks[10], poignet) * 1.15
    annulaire_tendu = distance(landmarks[16], poignet) > distance(landmarks[14], poignet) * 1.15
    auriculaire_tendu = distance(landmarks[20], poignet) > distance(landmarks[18], poignet) * 1.15

    autres_plies = not majeur_tendu and not annulaire_tendu and not auriculaire_tendu
    autres_plies1 = not annulaire_tendu and not auriculaire_tendu

    # Pouce levé
    pouce_leve = landmarks[4].y < landmarks[3].y - 0.04

    # Doigts horizontaux (delta X > delta Y)
    dx = abs(landmarks[8].x - landmarks[5].x)
    dy = abs(landmarks[8].y - landmarks[5].y)
    index_horizontal = index_tendu and (dx > dy * 1.3)

    dx1 = abs(landmarks[12].x - landmarks[9].x)
    dy1 = abs(landmarks[12].y - landmarks[9].y)
    majeur_horizontal = majeur_tendu and (dx1 > dy1 * 1.3)

    dx2 = abs(landmarks[16].x - landmarks[13].x)
    dy2 = abs(landmarks[16].y - landmarks[13].y)
    annulaire_horizontal = annulaire_tendu and (dx2 > dy2 * 1.3)

    dx3 = abs(landmarks[20].x - landmarks[17].x)
    dy3 = abs(landmarks[20].y - landmarks[17].y)
    auriculaire_horizontal = auriculaire_tendu and (dx3 > dy3 * 1.3)

    geste_base = index_horizontal and pouce_leve and autres_plies
    geste_j2 = index_horizontal and majeur_horizontal and pouce_leve and autres_plies1
    geste_j3 = index_horizontal and majeur_horizontal and annulaire_horizontal and auriculaire_horizontal and not pouce_leve

    if geste_base and est_main_droite:
        return JOG_J1_PLUS, "GAUCHE (Main Droite - J1+)"
    if geste_base and est_main_gauche:
        return JOG_J1_MINUS, "DROITE (Main Gauche - J1-)"

    if geste_j2 and est_main_droite:
        return JOG_J2_PLUS, "BRAS AVANT (Main Droite - J2+)"
    if geste_j2 and est_main_gauche:
        return JOG_J2_MINUS, "BRAS ARRIERE (Main Gauche - J2-)"

    if geste_j3 and est_main_droite:
        return JOG_J3_PLUS, "AVANT-BRAS BAS (Main Droite - J3+)"
    if geste_j3 and est_main_gauche:
        return JOG_J3_MINUS, "AVANT-BRAS HAUT (Main Gauche - J3-)"

    return JOG_STOP, "ARRET"


def arreter_robot():
    """Stoppe immédiatement tout mouvement Dobot issu du suivi gestuel."""
    global _last_cmd, _current_label
    _last_cmd = JOG_STOP
    _current_label = "ARRET"
    try:
        dobot_driver.jog_stop()
    except Exception:
        pass


def toggle_gesture_control(enabled=None):
    """Active ou désactive le pilotage effectif des moteurs par les gestes."""
    global gesture_control_enabled
    if enabled is not None:
        gesture_control_enabled = bool(enabled)
    else:
        gesture_control_enabled = not gesture_control_enabled
    if not gesture_control_enabled:
        arreter_robot()
    return gesture_control_enabled


def get_gesture_status():
    """Renvoie le statut actuel pour l'API web."""
    return {
        "enabled": gesture_control_enabled,
        "label": _current_label,
        "cmd": _last_cmd
    }


def traiter_frame(frame, send_to_dobot=True):
    """
    Traite une image BGR (webcam) :
    1. Effet miroir pour un retour intuitif
    2. Détection MediaPipe
    3. Tracé des points et du squelette
    4. Décision du geste
    5. Transmission de la commande à dobot_driver
    """
    global _last_cmd, _current_label

    frame = cv2.flip(frame, 1)
    h, w, _ = frame.shape

    detector = get_detector()
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)

    detection_result = detector.detect(mp_image)

    current_cmd = JOG_STOP
    label = "ARRET (Aucune main)"

    if detection_result.hand_landmarks:
        hand_landmarks = detection_result.hand_landmarks[0]
        handedness_label = detection_result.handedness[0][0].category_name
        current_cmd, label = analyser_geste(hand_landmarks, handedness_label)

        # Dessiner le squelette de la main (lignes orange)
        for p1, p2 in HAND_CONNECTIONS:
            pt1 = (int(hand_landmarks[p1].x * w), int(hand_landmarks[p1].y * h))
            pt2 = (int(hand_landmarks[p2].x * w), int(hand_landmarks[p2].y * h))
            cv2.line(frame, pt1, pt2, (255, 102, 0), 2)

        # Dessiner les 21 points clés (cercles verts)
        for lm in hand_landmarks:
            cx, cy = int(lm.x * w), int(lm.y * h)
            cv2.circle(frame, (cx, cy), 5, (0, 255, 0), -1)

    _current_label = label

    # Transmission à dobot_driver uniquement si activé
    if send_to_dobot:
        if gesture_control_enabled:
            if current_cmd != _last_cmd:
                if current_cmd == JOG_STOP:
                    dobot_driver.jog_stop()
                elif current_cmd in CMD_MAPPING:
                    axis, direction = CMD_MAPPING[current_cmd]
                    dobot_driver.jog_start(axis, direction)
                _last_cmd = current_cmd
            elif current_cmd != JOG_STOP:
                # Rafraîchit le battement JOG pour éviter le timeout du watchdog
                dobot_driver.jog_beat()
        else:
            if _last_cmd != JOG_STOP:
                dobot_driver.jog_stop()
                _last_cmd = JOG_STOP

    # Incrustation du texte en haut de l'image
    if not gesture_control_enabled:
        badge_text = f"[PILOTAGE EN PAUSE] {label}"
        text_color = (0, 165, 255)  # Orange
    elif current_cmd == JOG_STOP:
        badge_text = label
        text_color = (0, 0, 255)    # Rouge
    else:
        badge_text = f"> {label}"
        text_color = (0, 255, 0)    # Vert

    # Bandeau semi-transparent en haut
    cv2.rectangle(frame, (0, 0), (w, 50), (20, 20, 20), -1)
    cv2.putText(frame, badge_text, (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, text_color, 2)

    return frame, label, current_cmd


# --- MODE AUTONOME (SI LANCÉ HORS DU SERVEUR WEB) ---
def main():
    print("Démarrage de la détection gestuelle en mode autonome...")
    if not dobot_driver.init_dobot():
        print("Erreur : impossible de connecter le Dobot. Vérifie le port et l'alimentation.")
        return

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cap.isOpened():
        print("Impossible d'ouvrir la webcam.")
        return

    print("Contrôle gestuel actif. Appuie sur 'Q' dans la fenêtre vidéo pour quitter.")
    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            frame_annotee, label, cmd = traiter_frame(frame, send_to_dobot=True)
            cv2.imshow("Detection Gestuelle Dobot", frame_annotee)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    finally:
        arreter_robot()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
