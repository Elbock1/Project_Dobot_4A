"""Tests de non-régression des correctifs (aucun matériel requis)."""
import struct
import threading
import time

import pytest

from app.core.commandes import analyser_regles_texte, CommandeTrierTout
from app.core.executeur import ExecuteurCommandes
from app.core.securite import VerificateurSecurite
from app.main import charger_configuration
from app.robot import protocole
from app.robot.controleur import ControleurDobot, DobotSecurise


class Espion:
    def __init__(self):
        self.trames = []

    def _send_command(self, msg, wait=False):
        self.trames.append(bytes(msg.bytes()))


def test_octet_ctrl_des_trames():
    e = Espion()
    protocole.envoyer_pas_jog(e, True, 1)
    protocole.arreter_et_vider_file(e)
    protocole.verifier_alarmes(e)
    assert [(t[3], t[4]) for t in e.trames] == [(73, 1), (242, 1), (245, 1), (240, 1), (20, 0)]


def test_mock_robot_force_la_simulation(monkeypatch):
    monkeypatch.delenv("SIMULATION_ROBOT", raising=False)
    monkeypatch.setenv("MOCK_ROBOT", "true")
    assert charger_configuration()["robot"]["simulation"] is True


def _controleur():
    c = ControleurDobot(simulation=True, securite=VerificateurSecurite())
    c.initialiser()
    return c


def test_arret_interrompt_un_deplacement():
    c = _controleur()
    fil = threading.Thread(target=c.deplacer_vers, args=(120, -180, 40, 0, True))
    fil.start()
    time.sleep(0.4)
    c.arret_urgence()
    fil.join(timeout=2)
    assert not fil.is_alive()
    avant = c.appareil.pose()[:3]
    time.sleep(0.4)
    assert c.appareil.pose()[:3] == avant
    assert c.verrou.acquire(timeout=1)
    c.verrou.release()


class FauxPortDobot:
    """Bras qui accepte un mouvement mais ne le termine jamais."""
    def __init__(self):
        self.tampon = bytearray()

    @property
    def in_waiting(self):
        return len(self.tampon)

    def write(self, trame):
        ident = trame[3]
        params = {10: struct.pack("<8f", 250, 0, 50, 0, 0, 0, 0, 0),
                  84: struct.pack("<Q", 1), 20: bytes(16)}.get(ident, b"")
        corps = bytes([ident, trame[4]]) + params
        self.tampon += bytes([0xAA, 0xAA, len(corps)]) + corps + bytes([-sum(corps) & 255])

    def read(self, n):
        extrait = bytes(self.tampon[:n])
        del self.tampon[:n]
        return extrait


@pytest.mark.skipif(DobotSecurise is None, reason="pydobot non installé")
def test_arret_ne_bloque_pas_avec_pydobot():
    appareil = object.__new__(DobotSecurise)
    appareil.ser, appareil.lock = FauxPortDobot(), threading.Lock()
    appareil.verbose, appareil._port_etabli = False, True
    c = ControleurDobot()
    c.appareil = appareil
    fil = threading.Thread(target=c.deplacer_vers, args=(200, 0, 30, 0, True), daemon=True)
    fil.start()
    time.sleep(0.8)
    c.arret_urgence()
    fil.join(timeout=4)
    assert not fil.is_alive()


def test_jog_stoppe_a_la_limite_et_peut_revenir():
    c = _controleur()

    def jog(sens, duree):
        c.demarrer_jog("Z", sens)
        fin = time.time() + duree
        while time.time() < fin:
            c.battement_jog()
            time.sleep(0.1)

    jog(1, 3.0)
    assert c.jog_actif is False
    assert c.appareil.pose()[2] <= 150
    haut = c.appareil.pose()[2]
    jog(-1, 0.6)
    assert c.appareil.pose()[2] < haut
    c.arreter_jog()


@pytest.mark.parametrize("texte, action", [
    ("arrête la ventouse", "suction"),
    ("désactive la ventouse", "suction"),
    ("arrete", "stop"),
    ("arrête le bras et la ventouse", "stop"),
    ("va à x=200, y=0, z=30", "move_to"),
])
def test_analyse_texte(texte, action):
    assert analyser_regles_texte(texte).action == action


def test_analyse_objet_et_phrase_composee():
    cmd = analyser_regles_texte("mets le cylindre vert dans le bac 2")
    assert (cmd.objet.forme, cmd.objet.couleur, cmd.destination) == ("cylindre", "vert", "bac_2")
    assert analyser_regles_texte("va à gauche puis monte de 20") is None


def test_commande_non_implementee_refusee():
    executeur = ExecuteurCommandes(_controleur(), VerificateurSecurite())
    assert executeur.soumettre(CommandeTrierTout())["ok"] is False


def test_recalage_automatique_a_la_connexion_reelle(monkeypatch):
    class FauxDobotConnecte:
        def __init__(self):
            self.trames = []
            self.vitesse = None

        def speed(self, v, a):
            self.vitesse = (v, a)

        def pose(self):
            return [250.0, 0.0, 50.0, 0.0, 0.0, 25.0, 45.0, 0.0]

        def _send_command(self, msg, wait=False):
            self.trames.append(msg.id)
            class Rep:
                params = list(struct.pack("<4f", 250.0, 0.0, 50.0, 0.0)) if msg.id == 30 else []
            return Rep()

    faux = FauxDobotConnecte()
    appels_recalage = []

    c = ControleurDobot(simulation=False, securite=VerificateurSecurite())
    monkeypatch.setattr(c, "_connecter_serie", lambda port: faux)
    monkeypatch.setattr(c, "demarrer_recalage_asynchrone", lambda: appels_recalage.append(True) or c.obtenir_statut())
    c.initialiser()
    c._en_cours = False

    assert c.mode_simulation is False
    assert len(appels_recalage) == 1


@pytest.mark.skipif(DobotSecurise is None, reason="pydobot non installé")
def test_jog_manuel_reactif_sans_delai_pydobot():
    appareil = object.__new__(DobotSecurise)
    appareil.ser, appareil.lock = FauxPortDobot(), threading.Lock()
    appareil.verbose, appareil._port_etabli = False, True

    c = ControleurDobot(simulation=False, securite=VerificateurSecurite())
    c.appareil = appareil

    t0 = time.perf_counter()
    for _ in range(5):
        res_start = c.demarrer_jog("J1", 1)
        assert res_start["jog_actif"] is True
        res_stop = c.arreter_jog()
        assert res_stop["jog_actif"] is False
    duree = time.perf_counter() - t0
    assert duree < 0.4


def test_declencher_recalage_sequence_materielle():
    class EspionRecalage:
        def __init__(self, reponse=True):
            self.trames = []
            self.reponse = reponse

        def _send_command(self, msg, wait=False):
            self.trames.append((msg.id, msg.ctrl, bytes(msg.params)))
            return object() if self.reponse else None

    espion = EspionRecalage(reponse=True)
    protocole.declencher_commande_recalage(espion)
    assert espion.trames == [
        (245, 1, b""),
        (31, 3, b"\x00\x00\x00\x00"),
        (240, 1, b""),
    ]

    espion_echec = EspionRecalage(reponse=False)
    with pytest.raises(RuntimeError):
        protocole.declencher_commande_recalage(espion_echec)


def test_manuel_html_mise_en_page_et_css(monkeypatch):
    monkeypatch.setenv("MOCK_ROBOT", "true")
    from app.main import creer_application
    app = creer_application()
    app.config["TESTING"] = True
    with app.test_client() as client:
        res = client.get("/manuel")
        assert res.status_code == 200
        html = res.data.decode("utf-8")
        assert "/static/css/style.css" in html
        assert "/static/style.css" not in html
        assert 'class="gamepad"' in html
        assert "fa-circle-stop" in html
        assert "fa-octagon-xmark" not in html


def test_regles_texte_naturelles_et_vue_texte(monkeypatch):
    from app.core.commandes import CommandeJogTemporise, CommandeDeplacerRelatif, CommandeDeplacerVers

    cmd_g = analyser_regles_texte("va à gauche")
    assert isinstance(cmd_g, CommandeJogTemporise) and cmd_g.direction == "gauche"

    cmd_d_dur = analyser_regles_texte("tourne à droite pendant 1.5 s")
    assert isinstance(cmd_d_dur, CommandeJogTemporise) and cmd_d_dur.direction == "droite" and cmd_d_dur.duree == 1.5

    cmd_av = analyser_regles_texte("avance de 20")
    assert isinstance(cmd_av, CommandeDeplacerRelatif) and cmd_av.axe == "X" and cmd_av.pas == 20.0

    cmd_rec = analyser_regles_texte("recule de 15")
    assert isinstance(cmd_rec, CommandeDeplacerRelatif) and cmd_rec.axe == "X" and cmd_rec.pas == -15.0

    cmd_y = analyser_regles_texte("va à gauche de 25")
    assert isinstance(cmd_y, CommandeDeplacerRelatif) and cmd_y.axe == "Y" and cmd_y.pas == 25.0

    cmd_abs = analyser_regles_texte("va à 200 0 30")
    assert isinstance(cmd_abs, CommandeDeplacerVers) and (cmd_abs.x, cmd_abs.y, cmd_abs.z) == (200.0, 0.0, 30.0)

    monkeypatch.setenv("MOCK_ROBOT", "true")
    from app.main import creer_application
    app = creer_application()
    app.config["TESTING"] = True
    with app.test_client() as client:
        res_html = client.get("/texte")
        assert res_html.status_code == 200
        html = res_html.data.decode("utf-8")
        assert "<!DOCTYPE html>" in html
        assert "css/style.css" in html
        assert "font-awesome" in html

        res_api = client.post("/api/texte", json={"commande": "va à gauche"})
        assert res_api.status_code == 200
        assert res_api.get_json()["ok"] is True
        assert res_api.get_json()["commande_json"]["action"] == "jog_duree"

        res_seq = client.post(
            "/api/texte",
            json={"commande": "bouge a gauche pendant 1 seconde, en haut 1 seconde et pour finir 1 seconde a droite"},
        )
        assert res_seq.status_code == 200
        d_seq = res_seq.get_json()
        assert d_seq["ok"] is True
        assert d_seq["source"] == "regles"
        actions = [a["commande"] for a in d_seq["actions_executees"]]
        assert len(actions) == 3
        assert [(a["direction"], a["duree"]) for a in actions] == [
            ("gauche", 1.0),
            ("haut", 1.0),
            ("droite", 1.0),
        ]

        res_gestes_page = client.get("/gestes")
        assert res_gestes_page.status_code == 200
        assert client.get("/api/gestes/statut").get_json()["actif"] is True


def test_pince_texte_effecteur_et_voix(monkeypatch):
    from app.core.commandes import CommandePince, analyser_sequence_texte

    # Textes variés pour la pince (3 états : fermer, ouvrir, désactiver)
    assert isinstance(analyser_regles_texte("active la pince"), CommandePince)
    assert analyser_regles_texte("active la pince").mode == "fermer"
    c_open = analyser_regles_texte("ouvre la pince")
    assert isinstance(c_open, CommandePince) and c_open.mode == "ouvrir" and c_open.activer is False
    c_off = analyser_regles_texte("désactive la pince")
    assert isinstance(c_off, CommandePince) and c_off.mode == "desactiver" and c_off.activer is False
    c_stop_pince = analyser_regles_texte("arrête la pince")
    assert isinstance(c_stop_pince, CommandePince) and c_stop_pince.mode == "desactiver"

    seq = analyser_sequence_texte("va à gauche puis ferme la pince")
    assert seq is not None and len(seq) == 2
    assert isinstance(seq[1], CommandePince) and seq[1].activer is True

    # Vérifie que regler_effecteur sur matériel réel déclenche grip() puis ID_DEMARRER_FILE (240),
    # et que "desactiver" envoie ID 63 avec [0, 0]
    class FauxDobotPince:
        def __init__(self):
            self.appels = []

        def grip(self, enable):
            self.appels.append(("grip", enable))

        def _send_command(self, msg, wait=False):
            self.appels.append(("cmd", msg.id, msg.ctrl, list(msg.params)))
            class Rep:
                params = []
            return Rep()

    c = ControleurDobot(simulation=False, securite=VerificateurSecurite())
    faux = FauxDobotPince()
    c.appareil = faux
    res = c.regler_effecteur("pince", "fermer")
    assert res["pince"] is True
    assert res["pince_etat"] == "fermee"
    assert ("grip", True) in faux.appels
    assert ("cmd", 240, 1, []) in faux.appels

    res_dis = c.regler_effecteur("pince", "desactiver")
    assert res_dis["pince"] is False
    assert res_dis["pince_etat"] == "desactivee"
    assert ("cmd", 63, 3, [0, 0]) in faux.appels

    # Route /manuel (3 boutons pince), /api/effecteur, /voix et /api/voix
    monkeypatch.setenv("MOCK_ROBOT", "true")
    from app.main import creer_application
    app = creer_application()
    app.config["TESTING"] = True
    with app.test_client() as client:
        html_manuel = client.get("/manuel").data.decode("utf-8")
        assert "setGripper('ouvrir')" in html_manuel
        assert "setGripper('fermer')" in html_manuel
        assert "setGripper('desactiver')" in html_manuel

        assert client.post("/api/effecteur", json={"outil": "pince", "mode": "ouvrir"}).get_json()["pince_etat"] == "ouverte"
        assert client.post("/api/effecteur", json={"outil": "pince", "mode": "fermer"}).get_json()["pince_etat"] == "fermee"
        assert client.post("/api/effecteur", json={"outil": "pince", "mode": "desactiver"}).get_json()["pince_etat"] == "desactivee"

        assert client.get("/voix").status_code == 200
        r_voix = client.post("/api/voix", json={"transcript": "ferme la pince"})
        assert r_voix.status_code == 200
        d_voix = r_voix.get_json()
        assert d_voix["ok"] is True
        assert d_voix["transcript"] == "ferme la pince"
        assert d_voix["commande_json"]["action"] in ("gripper", "pince")
        assert d_voix["commande_json"]["activer"] is True


def test_camera_liberee_apres_deconnexion_clients(monkeypatch):
    import numpy as np
    from app.vision.camera import ServiceCamera

    relache = []

    class FausseCam:
        def isOpened(self):
            return True

        def set(self, *_args):
            return True

        def read(self):
            return True, np.zeros((480, 640, 3), dtype=np.uint8)

        def release(self):
            relache.append(True)

    cam = ServiceCamera()
    cam.arreter()
    monkeypatch.setattr(cam, "_ouvrir_camera", lambda: FausseCam())

    cam.acquerir_flux()
    time.sleep(0.15)
    assert cam.en_cours is True

    cam.liberer_flux(delai=0.05)
    time.sleep(0.25)
    assert cam.en_cours is False
    assert len(relache) >= 1
