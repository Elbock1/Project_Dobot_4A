import struct
import time

from pydobot.message import Message
import homing

# Dobot Magician protocol: SetJOGCmd (0x49)
ID_JOG_CMD = 73
JOG_MODE_JOINT = 1

# Exact JOG constants from your gesture script
JOG_STOP = 0
JOG_J1_PLUS = 1   # Rotation base gauche (left)
JOG_J1_MINUS = 2  # Rotation base droite (right)
JOG_J2_PLUS = 3   # Bras arrière vers l'avant/bas (forward)
JOG_J2_MINUS = 4  # Bras arrière vers l'arrière/haut (backward)
JOG_J3_PLUS = 5   # Avant-bras vers le bas (down)
JOG_J3_MINUS = 6  # Avant-bras vers le haut (up)

DIRECTION_TO_JOG = {
    "left": JOG_J1_PLUS,
    "right": JOG_J1_MINUS,
    "forward": JOG_J2_PLUS,
    "backward": JOG_J2_MINUS,
    "down": JOG_J3_PLUS,
    "up": JOG_J3_MINUS,
}


def open_dobot():
    """Connecte le Dobot en utilisant SafeDobot depuis homing.py."""
    port = homing.PORT
    print(f"[CONNECT] Opening Dobot on {port} via homing.SafeDobot...", flush=True)
    return homing.SafeDobot(port=port, verbose=True)


def send_jog(device, jog_cmd: int):
    """Envoie une commande JOG articulaire brute au Dobot."""
    msg = Message()
    msg.id = ID_JOG_CMD
    msg.ctrl = 1  # write, immediate
    msg.params = bytearray(struct.pack("<BB", JOG_MODE_JOINT, jog_cmd))
    return device._send_command(msg)


def jog_move(direction: str, duration: float = 3.0) -> str:
    """Connecte le Dobot, bouge dans la direction demandée, puis stoppe."""
    direction_key = direction.lower().strip()
    if direction_key not in DIRECTION_TO_JOG:
        raise ValueError(f"Direction invalide: {direction!r}")

    jog_cmd = DIRECTION_TO_JOG[direction_key]
    bot = open_dobot()

    try:
        print(f"[MOVEMENT] Start JOG '{direction_key}' (cmd={jog_cmd}) for {duration}s", flush=True)
        send_jog(bot, jog_cmd)
        time.sleep(duration)
    finally:
        # Toujours arrêter les moteurs même en cas d'erreur
        try:
            print("[MOVEMENT] Sending JOG_STOP (cmd=0)...", flush=True)
            send_jog(bot, JOG_STOP)
        finally:
            bot.close()

    return f"Moved {direction_key} for {duration:.1f}s and stopped."