import struct
import threading
import time

import serial
from pydobot import Dobot
from pydobot.message import Message

PORT = 'COM4'

# IDs du protocole Dobot
ID_ALARMS_STATE = 20        # lecture (rw=0) des alarmes
ID_CLEAR_ALARMS = 21        # effacement (rw=1) des alarmes
ID_JOG_JOINT_PARAMS = 70
ID_JOG_COORD_PARAMS = 71
ID_JOG_COMMON_PARAMS = 72
ID_JOG_CMD = 73
ID_QUEUE_START = 240        # démarre l'exécution de la file
ID_QUEUE_FORCE_STOP = 242   # arrêt immédiat
ID_QUEUE_CLEAR = 245        # vide la file

JOG_CMDS = {"X": 1, "Y": 3, "Z": 5, "R": 7}        # repère cartésien, +1 pour le sens négatif
JOINT_CMDS = {"J1": 1, "J2": 3, "J3": 5, "J4": 7}  # repère articulaire, +1 pour le sens négatif

# --- Vitesses -------------------------------------------------------------
VELOCITY = 200
ACCELERATION = 200
JOG_VELOCITY = 150
JOG_ACCELERATION = 300
JOG_RATIO = 100             # pourcentage appliqué par le contrôleur (0-100)

# Sécurité : arrêt automatique du JOG si plus de signal reçu pendant ce délai
JOG_TIMEOUT = 0.5

device = None
lock = threading.Lock()     # un seul échange série à la fois (Flask est multi-thread)
last_message = ""

jog_active = False
jog_joint = False           # dernier JOG : articulaire ou cartésien
jog_ratio = JOG_RATIO
last_beat = 0.0
_watchdog_started = False

# Cible courante mémorisée (mise à jour à chaque lecture de pose)
target = {"x": 200.0, "y": 0.0, "z": 50.0, "r": 0.0,
          "j1": 0.0, "j2": 0.0, "j3": 0.0, "j4": 0.0}


# --- PRIMITIVES DE COMMUNICATION SÉRIE DOBOT ---

def _send(device, cmd_id, rw, queued=False, params=None):
    """Envoie une trame brute au Dobot et renvoie la réponse."""
    msg = Message()
    msg.id = cmd_id
    msg.rw = rw
    msg.is_queued = queued
    if params is not None:
        msg.params = bytearray(params)
    return device._send_command(msg)


def connect_dobot(port_name=PORT, max_retries=5):
    """Tente de connecter le Dobot avec purge préventive du port série."""
    for attempt in range(1, max_retries + 1):
        try:
            print(f"Tentative de connexion ({attempt}/{max_retries})...")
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


def check_alarms(device):
    """True si au moins une alarme est active."""
    response = _send(device, ID_ALARMS_STATE, rw=False)
    if response and response.params:
        return any(byte != 0 for byte in response.params)
    return False


def clear_alarms(device):
    """Efface les alarmes (ID 21)."""
    _send(device, ID_CLEAR_ALARMS, rw=True)


def stop_and_clear(device):
    """Arrêt immédiat + purge de la file + redémarrage de l'exécution."""
    _send(device, ID_QUEUE_FORCE_STOP, rw=True)
    _send(device, ID_QUEUE_CLEAR, rw=True)
    _send(device, ID_QUEUE_START, rw=True)


def _state(message=None, ok=True):
    global last_message
    if message is not None:
        last_message = message
    return {**target, "busy": False, "ok": ok, "message": last_message}


def _resync():
    """Recale la pose mémorisée sur la vraie pose du robot."""
    pose = device.pose()
    if pose:
        target.update(x=pose[0], y=pose[1], z=pose[2], r=pose[3])
        if len(pose) >= 8:
            target.update(j1=pose[4], j2=pose[5], j3=pose[6], j4=pose[7])


def _recover_from_alarm():
    """Arrête, purge la file, redémarre l'exécution et efface l'alarme."""
    stop_and_clear(device)
    clear_alarms(device)


def _send_jog(cmd, joint=None):
    """cmd = 0 : arrêt ; 1..8 : X+/X-/Y+/Y-/Z+/Z-/R+/R- (ou J1+/J1-/...)."""
    if joint is None:
        joint = jog_joint
    _send(device, ID_JOG_CMD, rw=True, params=[1 if joint else 0, cmd])


def _configure_jog():
    coord = struct.pack('<8f',
                        JOG_VELOCITY, JOG_VELOCITY, JOG_VELOCITY, JOG_VELOCITY,
                        JOG_ACCELERATION, JOG_ACCELERATION, JOG_ACCELERATION, JOG_ACCELERATION)
    _send(device, ID_JOG_COORD_PARAMS, rw=True, params=coord)
    _send(device, ID_JOG_JOINT_PARAMS, rw=True, params=coord)   # même format (4 vitesses + 4 accélérations)
    common = struct.pack('<2f', jog_ratio, jog_ratio)
    _send(device, ID_JOG_COMMON_PARAMS, rw=True, params=common)


def init_dobot():
    global device, _watchdog_started
    device = connect_dobot(PORT)
    if device is None:
        print("Erreur de connexion Dobot.")
        return False

    try:
        device.speed(VELOCITY, ACCELERATION)
    except Exception as e:
        print(f"Réglage de vitesse PTP impossible : {e}")

    try:
        _configure_jog()
    except Exception as e:
        print(f"Réglage de vitesse JOG impossible : {e}")

    try:
        clear_alarms(device)
        _resync()
    except Exception as e:
        print(f"Initialisation partielle : {e}")

    if not _watchdog_started:
        _watchdog_started = True
        threading.Thread(target=_watchdog, daemon=True).start()

    print("Dobot connecté avec succès !")
    return True


# ------------------------------------------------------------------ JOG

def jog_start(axis, direction):
    """Appui sur un bouton : le bras bouge tant qu'on ne l'arrête pas."""
    global jog_active, jog_joint, last_beat

    if device is None:
        return _state("Dobot non connecté.", ok=False)

    axis = str(axis).upper()
    if axis in JOG_CMDS:
        joint, base = False, JOG_CMDS[axis]
    elif axis in JOINT_CMDS:
        joint, base = True, JOINT_CMDS[axis]
    else:
        return _state(f"Axe inconnu : {axis}", ok=False)

    try:
        positive = float(direction) > 0
    except (TypeError, ValueError):
        return _state("Sens invalide.", ok=False)

    cmd = base + (0 if positive else 1)

    with lock:
        try:
            note = ""
            if check_alarms(device):
                _recover_from_alarm()
                note = " (alarme précédente effacée)"

            _send_jog(cmd, joint)
            jog_joint = joint
            jog_active = True
            last_beat = time.time()
            return _state(f"Axe {axis} {'+' if positive else '-'}{note}")

        except Exception as e:
            print(f"Erreur JOG start : {e}")
            jog_active = False
            return _state(f"Erreur mouvement : {e}", ok=False)


def jog_beat():
    """Battement envoyé par la page ~10x/s tant que le bouton est maintenu."""
    global jog_active, last_beat

    if device is None:
        return _state()

    with lock:
        if not jog_active:
            return _state()
        last_beat = time.time()
        try:
            _resync()
            if check_alarms(device):
                _send_jog(0)
                jog_active = False
                _recover_from_alarm()
                _resync()
                return _state("Fin de course atteinte : relâche et choisis une autre direction.")
            return _state()
        except Exception as e:
            print(f"Erreur JOG beat : {e}")
            return _state(f"Erreur : {e}", ok=False)


def jog_stop():
    """Relâchement du bouton."""
    global jog_active

    if device is None:
        return _state("Dobot non connecté.", ok=False)

    with lock:
        try:
            _send_jog(0)
            jog_active = False
            if check_alarms(device):
                _recover_from_alarm()
                _resync()
                return _state("Fin de course atteinte (alarme effacée).")
            _resync()
            return _state("Prêt.")
        except Exception as e:
            print(f"Erreur JOG stop : {e}")
            jog_active = False
            return _state(f"Erreur : {e}", ok=False)


def _watchdog():
    """Arrête le JOG si les battements s'interrompent (sécurité)."""
    global jog_active
    while True:
        time.sleep(0.1)
        if jog_active and time.time() - last_beat > JOG_TIMEOUT:
            with lock:
                if jog_active and time.time() - last_beat > JOG_TIMEOUT:
                    try:
                        _send_jog(0)
                        print("[SECURITE] Battement perdu : JOG arrêté.")
                    except Exception as e:
                        print(f"[SECURITE] Arrêt JOG impossible : {e}")
                    finally:
                        jog_active = False


# ----------------------------------------------- Déplacement par pas (PTP)

def move_relative(axis, step):
    """Déplacement relatif par pas (conservé pour les autres modes)."""
    if device is None:
        return _state("Dobot non connecté.", ok=False)

    axis = str(axis).upper()
    if axis not in ("X", "Y", "Z", "R"):
        return _state(f"Axe inconnu : {axis}", ok=False)

    with lock:
        try:
            if check_alarms(device):
                _recover_from_alarm()
            _resync()

            new = dict(target)
            new[axis.lower()] += float(step)
            device.move_to(new["x"], new["y"], new["z"], new["r"], wait=False)
            target.update(new)
            return _state(f"Axe {axis} {float(step):+g} envoyé.")
        except Exception as e:
            print(f"Erreur mouvement : {e}")
            return _state(f"Erreur mouvement : {e}", ok=False)


def get_status():
    """Pose en direct quand le port série est libre (sinon dernière pose connue)."""
    if device is not None and not jog_active:
        if lock.acquire(blocking=False):
            try:
                _resync()
            except Exception:
                pass
            finally:
                lock.release()
    return _state()


# ------------------------------------------- Vitesse, effecteur, arrêt

def set_speed(ratio):
    """Curseur de vitesse (1-100 %), appliqué au JOG."""
    global jog_ratio
    try:
        ratio = max(1.0, min(100.0, float(ratio)))
    except (TypeError, ValueError):
        return _state("Vitesse invalide.", ok=False)

    jog_ratio = ratio
    if device is None:
        return _state("Dobot non connecté.", ok=False)

    with lock:
        try:
            _send(device, ID_JOG_COMMON_PARAMS, rw=True,
                  params=struct.pack('<2f', ratio, ratio))
            return _state(f"Vitesse réglée à {ratio:.0f} %.")
        except Exception as e:
            return _state(f"Erreur vitesse : {e}", ok=False)


def effector(tool, on):
    """Ventouse (suction) ou pince (gripper) : on = True / False."""
    if device is None:
        return _state("Dobot non connecté.", ok=False)

    on = bool(on)
    with lock:
        try:
            if tool == "suction":
                device.suck(on)
                return _state("Ventouse activée." if on else "Ventouse relâchée.")
            if tool == "gripper":
                device.grip(on)
                return _state("Pince fermée." if on else "Pince ouverte.")
            return _state(f"Outil inconnu : {tool}", ok=False)
        except Exception as e:
            print(f"Erreur effecteur : {e}")
            return _state(f"Erreur effecteur : {e}", ok=False)


def emergency_stop():
    """Arrêt immédiat : JOG, file de commandes, alarmes."""
    global jog_active
    got = lock.acquire(timeout=0.3)
    try:
        if device is None:
            return _state("Dobot non connecté.", ok=False)
        _send_jog(0)
        jog_active = False
        stop_and_clear(device)
        clear_alarms(device)
        if got:
            _resync()
        return _state("ARRÊT exécuté.")
    except Exception as e:
        print(f"Erreur arrêt : {e}")
        return _state(f"Erreur arrêt : {e}", ok=False)
    finally:
        if got:
            lock.release()
