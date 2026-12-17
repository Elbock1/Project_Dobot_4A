"""
app/main.py
Point d'entrée principal du serveur Flask Dobot AI Multimodale en français.
Initialise la configuration, le contrôleur robotique (réel ou simulé),
la sécurité, la file de tâches et le serveur web.
"""

import os
import socket
import sys
from pathlib import Path
import yaml
from flask import Flask

# Assure que la racine du projet est dans sys.path
RACINE_PROJET = Path(__file__).resolve().parent.parent
PROJECT_ROOT = RACINE_PROJET
if str(RACINE_PROJET) not in sys.path:
    sys.path.insert(0, str(RACINE_PROJET))

from app.robot.controleur import ControleurDobot, DobotController
from app.core.securite import VerificateurSecurite, SafetyChecker
from app.core.executeur import ExecuteurCommandes, CommandExecutor
from app.nlu.agent_llm import AgentRobotIA
from app.api.routes import creer_routes, create_routes


def charger_configuration() -> dict:
    """Charge la configuration depuis config/settings.yaml avec surcharge d'environnement."""
    chemin_config = RACINE_PROJET / "config" / "settings.yaml"
    cfg = {}
    if chemin_config.exists():
        with open(chemin_config, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

    # Surcharges optionnelles par variables d'environnement
    robot_cfg = cfg.setdefault("robot", {})
    if "DOBOT_PORT" in os.environ:
        robot_cfg["port"] = os.environ["DOBOT_PORT"]
    if "MOCK_ROBOT" in os.environ:
        # Les deux clés : "simulation" (yaml) est prioritaire sur "mock"
        valeur = os.environ["MOCK_ROBOT"].lower() in ("true", "1", "yes")
        robot_cfg["mock"] = robot_cfg["simulation"] = valeur
    if "SIMULATION_ROBOT" in os.environ:
        robot_cfg["simulation"] = os.environ["SIMULATION_ROBOT"].lower() in ("true", "1", "yes")

    return cfg


load_config = charger_configuration


def creer_application() -> Flask:
    """Factory de création de l'application Flask."""
    cfg = charger_configuration()

    # Chemins des templates et fichiers statiques
    dossier_templates = RACINE_PROJET / "app" / "web" / "templates"
    dossier_statique = RACINE_PROJET / "app" / "web" / "static"

    app = Flask(
        __name__,
        template_folder=str(dossier_templates),
        static_folder=str(dossier_statique)
    )

    # Initialisation des composants cœurs en français
    robot_cfg = cfg.get("robot", {})
    vitesses_cfg = cfg.get("vitesses") or cfg.get("speeds", {})
    safety_cfg = cfg.get("securite") or cfg.get("safety", {})

    mode_sim = robot_cfg.get("simulation") if "simulation" in robot_cfg else robot_cfg.get("mock", False)
    recalage_auto = robot_cfg.get("recalage_auto") if "recalage_auto" in robot_cfg else robot_cfg.get("auto_home", True)
    securite = VerificateurSecurite(safety_cfg)
    controleur = ControleurDobot(
        securite=securite,
        port=robot_cfg.get("port", "COM4"),
        debit_bauds=robot_cfg.get("debit_bauds") or robot_cfg.get("baudrate", 115200),
        simulation=mode_sim,
        delai_inactivite_jog=robot_cfg.get("delai_jog") or robot_cfg.get("jog_timeout", 0.5),
        frequence_telemetrie_hz=robot_cfg.get("frequence_telemetrie_hz") or robot_cfg.get("telemetry_rate_hz", 4.0),
        recalage_auto=recalage_auto,
        vitesse_jog=vitesses_cfg.get("vitesse_jog") or vitesses_cfg.get("jog_velocity", 50.0),
        acceleration_jog=vitesses_cfg.get("acceleration_jog") or vitesses_cfg.get("jog_acceleration", 100.0),
        ratio_jog=vitesses_cfg.get("ratio_jog_par_defaut") or vitesses_cfg.get("default_jog_ratio", 60.0)
    )
    controleur.initialiser()

    executeur = ExecuteurCommandes(controleur, securite)

    ia_cfg = cfg.get("ia", {})
    agent_ia = AgentRobotIA(
        executeur=executeur,
        modele=ia_cfg.get("modele_ollama"),
        url_base=ia_cfg.get("url_ollama"),
        temperature=ia_cfg.get("temperature", 0.0)
    )

    # Enregistrement des routes
    bp = creer_routes(controleur, executeur, securite, agent_ia=agent_ia)
    app.register_blueprint(bp)

    # Références attachées à l'app (français et rétrocompatibilité anglais)
    app.controleur_dobot = controleur
    app.dobot_controller = controleur
    app.executeur_commandes = executeur
    app.command_executor = executeur
    app.verificateur_securite = securite
    app.safety_checker = securite
    app.agent_ia = agent_ia

    return app


create_app = creer_application


def obtenir_ips_locales() -> list:
    """Retourne la liste des adresses IPv4 locales accessibles depuis le réseau (téléphone/Wi-Fi)."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip_principale = s.getsockname()[0]
        s.close()
        if ip_principale and not ip_principale.startswith("127."):
            ips.append(ip_principale)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


if __name__ == '__main__':
    cfg = charger_configuration()
    serveur_cfg = cfg.get("serveur") or cfg.get("server", {})
    hote = serveur_cfg.get("hote") or serveur_cfg.get("host", "0.0.0.0")
    port = int(serveur_cfg.get("port", 5000))

    # Active HTTPS automatiquement si un certificat a été généré (requis pour le micro sur mobile)
    cert_crt = RACINE_PROJET / "certs" / "server.crt"
    cert_key = RACINE_PROJET / "certs" / "server.key"
    contexte_ssl = (str(cert_crt), str(cert_key)) if cert_crt.exists() and cert_key.exists() else None
    schema = "https" if contexte_ssl else "http"

    application_flask = creer_application()
    print("=" * 60)
    print(f" Dobot AI Multimodale - Serveur démarré sur {schema}://{hote}:{port}")
    print(f"  -> Sur ce PC       : {schema}://localhost:{port}")
    for ip_loc in obtenir_ips_locales():
        print(f"  -> Sur téléphone   : {schema}://{ip_loc}:{port}")
    print("=" * 60)
    application_flask.run(host=hote, port=port, debug=False, threaded=True, ssl_context=contexte_ssl)
