import struct
import time

from pydobot import Dobot
from pydobot.message import Message

PORT = "COM3"

ID_HOME_CMD = 31           # 0x1F : Lancer le homing
ID_QUEUED_CMD_CLEAR = 245  # 0xF5 : Vider la file d'attente
ID_QUEUED_CMD_START = 240  # 0xF0 : Démarrer l'exécution de la file


class SafeDobot(Dobot):
    """Sous-classe de Dobot qui attend le réveil du port et lit des trames complètes."""

    def _send_command(self, msg, wait=False):
        if not getattr(self, "_port_settled", False):
            time.sleep(2.0)
            self.ser.reset_input_buffer()
            self._port_settled = True
        return super()._send_command(msg, wait=wait)

    def _read_message(self):
        deadline = time.time() + 2.5
        buf = bytearray()

        while time.time() < deadline:
            waiting = self.ser.in_waiting
            if waiting > 0:
                buf.extend(self.ser.read(waiting))

                while True:
                    idx = buf.find(b"\xaa\xaa")
                    if idx == -1:
                        break
                    if idx > 0:
                        del buf[:idx]  # Ignore les octets parasites avant AA AA
                    if len(buf) < 3:
                        break
                    payload_len = buf[2]
                    if payload_len < 2:
                        del buf[:2]    # Faux en-tête, on continue
                        continue
                    total_len = payload_len + 4
                    if len(buf) >= total_len:
                        msg = Message(bytes(buf[:total_len]))
                        if self.verbose:
                            print(f"pydobot: << {msg}")
                        return msg
                    break

            time.sleep(0.02)

        if self.verbose:
            print(f"pydobot: (timeout) octets bruts reçus ({len(buf)}): {buf.hex(' ')}")
        return None


def _send(device, cmd_id, rw, queued=False, params=None):
    msg = Message()
    msg.id = cmd_id
    msg.rw = rw
    msg.is_queued = queued
    if params is not None:
        msg.params = bytearray(params)
    return device._send_command(msg)


def run_homing(device, is_queued=True):
    _send(device, ID_QUEUED_CMD_CLEAR, rw=True, queued=False)

    payload = struct.pack("<I", 0)
    response = _send(device, ID_HOME_CMD, rw=True, queued=is_queued, params=payload)
    if response is None:
        raise RuntimeError("Échec de l'envoi de la commande de homing au DOBOT.")

    if is_queued:
        _send(device, ID_QUEUED_CMD_START, rw=True, queued=False)

    return response


if __name__ == "__main__":
    bot = None
    try:
        print(f"Connexion sur {PORT}...")
        bot = SafeDobot(port=PORT, verbose=True)
        print("Connecté ! Lancement du homing...")
        run_homing(bot)
        time.sleep(20)
        print("Homing terminé.")
    finally:
        if bot is not None:
            bot.close()