"""
tests/test_agent_nlu.py
Tests unitaires pour DobotSecurise (SafeDobot), le JOG temporisé (movement)
et l'agent NLU LangGraph/Ollama (app/nlu/agent_llm.py).
"""

import time
import pytest
from app.core.commandes import CommandeJogTemporise, analyser_dictionnaire_commande
from app.core.executeur import ExecuteurCommandes
from app.core.securite import VerificateurSecurite
from app.robot.controleur import ControleurDobot, DobotSecurise
from app.nlu.agent_llm import AgentRobotIA


def test_commande_jog_temporise():
    cmd = analyser_dictionnaire_commande({
        "action": "jog_duree",
        "direction": "gauche",
        "duree": 1.2
    })
    assert isinstance(cmd, CommandeJogTemporise)
    assert cmd.direction == "gauche"
    assert cmd.duree == 1.2

    # Alias anglais
    cmd_en = analyser_dictionnaire_commande({
        "action": "jog_timed",
        "direction": "up",
        "duration": 0.5
    })
    assert isinstance(cmd_en, CommandeJogTemporise)
    assert cmd_en.duree == 0.5

    # Durée hors bornes refusée par Pydantic
    with pytest.raises(Exception):
        CommandeJogTemporise(direction="gauche", duree=10.0)


def test_controleur_jog_duree_simulation():
    controleur = ControleurDobot(simulation=True)
    controleur.initialiser()

    j1_initial = controleur.obtenir_statut()["j1"]
    res = controleur.deplacer_jog_duree("gauche", 0.25)

    assert res["ok"] is True
    assert res["jog_actif"] is False
    assert res["j1"] > j1_initial

    res_invalide = controleur.deplacer_jog_duree("diagonale", 0.5)
    assert res_invalide["ok"] is False


def test_executeur_jog_temporise():
    controleur = ControleurDobot(simulation=True)
    controleur.initialiser()
    securite = VerificateurSecurite()
    executeur = ExecuteurCommandes(controleur, securite)

    res = executeur.soumettre(CommandeJogTemporise(direction="haut", duree=0.2))
    assert res["ok"] is True

    # Attente de la fin d'exécution en file FIFO
    time.sleep(0.45)
    assert controleur.obtenir_statut()["jog_actif"] is False


def test_agent_ia_soumission_et_indisponibilite(monkeypatch):
    controleur = ControleurDobot(simulation=True)
    controleur.initialiser()
    executeur = ExecuteurCommandes(controleur, VerificateurSecurite())
    agent = AgentRobotIA(executeur=executeur, modele="bras-robot:latest")

    # Soumission directe via la méthode interne des outils
    trace = agent._soumettre_commande(CommandeJogTemporise(direction="gauche", duree=0.2))
    assert '"succes":true' in trace.replace(" ", "")
    assert len(agent._actions_journal) == 1
    assert agent._actions_journal[0]["commande"]["action"] == "jog_duree"

    # Vérification du comportement sans LangGraph
    import app.nlu.agent_llm as mod_agent
    monkeypatch.setattr(mod_agent, "LANGGRAPH_DISPONIBLE", False)
    agent._usine_llm = None
    res_indispo = agent.executer_requete("tourne à gauche")
    assert res_indispo["ok"] is False
    assert res_indispo["source"] == "agent_ia_indisponible"


def test_dobot_securise_decodage_trame():
    if DobotSecurise is None:
        pytest.skip("pydobot non installé")

    class FauxPortSerie:
        def __init__(self, donnees: bytes):
            self._donnees = bytearray(donnees)

        @property
        def in_waiting(self) -> int:
            return len(self._donnees)

        def read(self, n: int) -> bytes:
            extrait = bytes(self._donnees[:n])
            del self._donnees[:n]
            return extrait

    # Trame Dobot valide : AA AA + len(2) + id(20) + ctrl(0) + checksum(236) précédée d'octets parasites
    # Checksum pydobot: (256 - (20 + 0) % 256) % 256 = 236 (0xEC)
    trame_valide = bytes([0xAA, 0xAA, 0x02, 20, 0x00, 236])
    bruit = bytes([0x00, 0xFF, 0x12])

    instance = object.__new__(DobotSecurise)
    instance.ser = FauxPortSerie(bruit + trame_valide)
    instance.verbose = False

    msg = instance._read_message()
    assert msg is not None
    assert msg.id == 20
