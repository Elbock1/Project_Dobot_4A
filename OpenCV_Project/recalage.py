"""
recalage.py

Utilisable de DEUX façons :
  1. importé par dobot_driver.py / web.py  -> run_recalage(device) (bouton HOME)
  2. lancé seul : python recalage.py        -> (web.py doit être arrêté, sinon
                                               COM4 est déjà occupé)

Rappel : un port COM ne peut être ouvert que par UN SEUL processus.
C'est pour cela que web.py appelle directement ce module au lieu de
lancer recalage.py dans un second processus.
"""

import struct
import time

import serial
from pydobot import Dobot
from pydobot.message import Message

PORT = 'COM4'

# IDs du protocole Dobot
ID_ALARMS_STATE = 20        # lecture (rw=0) des alarmes
ID_CLEAR_ALARMS = 21        # effacement (rw=1) des alarmes
ID_HOME_PARAMS = 30         # lecture des paramètres HOME
ID_HOME_CMD = 31            # lancement du homing (queued)
ID_QUEUE_START = 240        # démarre l'exécution de la file
ID_QUEUE_FORCE_STOP = 242   # arrêt immédiat
ID_QUEUE_CLEAR = 245        # vide la file


def _send(device, cmd_id, rw, queued=False, params=None):
    """Envoie une trame brute au Dobot et renvoie la réponse."""
    msg = Message()
    msg.id = cmd_id
    msg.rw = rw
    msg.is_queued = queued
    if params is not None:
        msg.params = bytearray(params)
    return device._send_command(msg)


# ---------------------------------------------------------------- CONNEXION

def connect_dobot(port_name=PORT, max_retries=5):
    """Tente de connecter le Dobot avec plusieurs essais."""
    for attempt in range(1, max_retries + 1):
        try:
            print(f"Tentative de connexion ({attempt}/{max_retries})...")

            # Purge préventive du buffer COM
            with serial.Serial(port_name, baudrate=115200, timeout=1) as ser:
                ser.reset_input_buffer()
                ser.reset_output_buffer()

            time.sleep(0.5)
            return Dobot(port=port_name, verbose=False)

        except AttributeError:
            print(" -> Erreur de trame reçue (NoneType). Nouvelle tentative...")
            time.sleep(1)
        except Exception as e:
            print(f" -> Erreur : {e}")
            time.sleep(1)

    return None


# ------------------------------------------------------------ POSITION HOME

def get_home_position(device):
    """Lit X/Y/Z/R de HOME enregistrés dans le contrôleur (4 float = 16 octets)."""
    response = _send(device, ID_HOME_PARAMS, rw=False)

    if response is None or not response.params:
        raise RuntimeError("Impossible de récupérer les paramètres HOME du DOBOT.")

    data = bytes(response.params)
    if len(data) < 16:
        raise RuntimeError(
            f"Réponse HOME invalide : {len(data)} octets reçus au lieu de 16."
        )

    return struct.unpack('<4f', data[:16])


# ------------------------------------------------------------------ ALARMES

def check_alarms(device):
    """True si au moins une alarme est active."""
    response = _send(device, ID_ALARMS_STATE, rw=False)
    if response and response.params:
        return any(byte != 0 for byte in response.params)
    return False


def clear_alarms(device):
    """Efface les alarmes (ID 21 ; l'ID 20 sert seulement à les LIRE)."""
    _send(device, ID_CLEAR_ALARMS, rw=True)


def stop_and_clear(device):
    """
    Arrêt immédiat + purge de la file + redémarrage de l'exécution.
    (240 = START exec : sans lui, plus aucun mouvement n'est exécuté après l'arrêt.)
    """
    _send(device, ID_QUEUE_FORCE_STOP, rw=True)
    _send(device, ID_QUEUE_CLEAR, rw=True)
    _send(device, ID_QUEUE_START, rw=True)


# ------------------------------------------------------------------- POSE

def print_pose(device, title="Pose"):
    pose = device.pose()
    if pose:
        x, y, z, r = pose[:4]
        print(f"\n{title}")
        print("--------------------------------")
        print(f"X = {x:.2f} mm")
        print(f"Y = {y:.2f} mm")
        print(f"Z = {z:.2f} mm")
        print(f"R = {r:.2f} °")
        print("--------------------------------")
        return x, y, z, r
    return None


def compare_with_home(device, home, tolerance=2.0):
    """Compare la pose actuelle à HOME (tolérance en mm / degrés)."""
    pose = device.pose()
    if not pose:
        return False

    cx, cy, cz, cr = pose[:4]
    hx, hy, hz, hr = home

    dx, dy, dz, dr = abs(cx - hx), abs(cy - hy), abs(cz - hz), abs(cr - hr)

    print("\nComparaison avec HOME")
    print("--------------------------------")
    print(f"ΔX = {dx:.2f}\nΔY = {dy:.2f}\nΔZ = {dz:.2f}\nΔR = {dr:.2f}")
    print("--------------------------------")

    return max(dx, dy, dz, dr) <= tolerance


# ------------------------------------------------------ DEPLACEMENT SECURISE

def safe_move_to(device, target_x, target_y, target_z, target_r,
                 home_x, home_y, home_z, home_r):
    """
    Déplacement surveillé : en cas d'alarme -> arrêt, purge, effacement,
    retour à HOME.
    """
    print(f"\nMouvement vers -> X: {target_x:.2f}, Y: {target_y:.2f}, Z: {target_z:.2f}")

    device.move_to(target_x, target_y, target_z, target_r, wait=False)

    start_time = time.time()
    timeout = 15

    while time.time() - start_time < timeout:

        if check_alarms(device):
            print("\n[ALERTE] Une alarme a été détectée !")
            stop_and_clear(device)
            time.sleep(0.2)
            clear_alarms(device)
            time.sleep(0.5)

            print("\nRetour vers la position HOME...")
            device.move_to(home_x, home_y, home_z, home_r, wait=True)
            print("Retour HOME terminé.")
            return False

        current_pose = device.pose()
        if current_pose:
            cx, cy, cz = current_pose[:3]
            if (abs(cx - target_x) < 1.0 and abs(cy - target_y) < 1.0
                    and abs(cz - target_z) < 1.0):
                print("Cible atteinte sans alarme.")
                return True

        time.sleep(0.1)

    print("\n[ERREUR] Timeout atteint pendant le déplacement.")
    stop_and_clear(device)
    return False


# ---------------------------------------------------------------- RECALAGE

def _start_homing(device):
    if hasattr(device, 'home'):
        device.home()
    else:
        # HOMECmd : 4 octets de paramètre (réservés), commande en file
        _send(device, ID_HOME_CMD, rw=True, queued=True, params=[0, 0, 0, 0])


def _wait_until_still(device, min_wait=3.0, stable_for=2.0, timeout=40.0):
    """
    Remplace le time.sleep(15) : attend que la pose ne bouge plus
    pendant `stable_for` secondes (max `timeout`).
    """
    time.sleep(min_wait)
    start = time.time()
    last, since = None, None

    while time.time() - start < timeout:
        pose = device.pose()
        if pose:
            current = tuple(round(v, 1) for v in pose[:4])
            if current == last:
                if since is None:
                    since = time.time()
                elif time.time() - since >= stable_for:
                    return True
            else:
                last, since = current, None
        time.sleep(0.25)

    return False


def run_recalage(device, test_move=False, tolerance=2.0):
    """
    Procédure complète de recalage HOME sur un Dobot DÉJÀ connecté.

    Renvoie {"ok": bool, "message": str, "pose": tuple | None}
    """
    print("\n================================")
    print("      RECALAGE HOME DOBOT")
    print("================================")

    # 1. Position HOME enregistrée
    home = None
    try:
        home = get_home_position(device)
        print("\nPOSITION HOME ENREGISTREE")
        print(f"X_HOME = {home[0]:.2f} | Y_HOME = {home[1]:.2f} | "
              f"Z_HOME = {home[2]:.2f} | R_HOME = {home[3]:.2f}")
    except Exception as e:
        print(f"[WARN] Lecture HOME impossible : {e}")

    # 2. Alarmes
    clear_alarms(device)
    time.sleep(0.5)

    # 3. Homing
    print("\nRecalage en cours...")
    _start_homing(device)

    # 4. Attente de la fin du mouvement
    finished = _wait_until_still(device)
    if not finished:
        print("[WARN] Le robot bouge encore après le délai maximal.")

    # 5. Pose réelle + comparaison
    pose = print_pose(device, "Position réelle après recalage")
    ok = bool(pose)
    if pose and home:
        ok = compare_with_home(device, home, tolerance)
        print("\n✓ Robot positionné autour de HOME." if ok
              else "\n⚠ La position diffère de la position HOME enregistrée.")

    # 6. Déplacement de test (uniquement en mode autonome)
    if test_move and home:
        hx, hy, hz, hr = home
        safe_move_to(device, hx + 60, hy + 60, hz, hr, hx, hy, hz, hr)

    return {
        "ok": ok,
        "message": "Recalage terminé." if ok else "Recalage terminé avec un écart.",
        "pose": pose,
    }


# ------------------------------------------------------- MODE AUTONOME

def main():
    device = connect_dobot(PORT)
    if not device:
        print(f"\nImpossible d'établir la communication avec le Dobot sur {PORT}.")
        print("Vérifie que web.py et DobotStudio sont fermés (port COM verrouillé).")
        return

    try:
        run_recalage(device, test_move=True)
    except Exception as e:
        print(f"\nErreur durant l'exécution : {e}")
    finally:
        device.close()
        print("\nDéconnexion du Dobot.")


if __name__ == '__main__':
    main()