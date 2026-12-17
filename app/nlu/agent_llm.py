"""
app/nlu/agent_llm.py
Agent conversationnel LangGraph + Ollama (adapté en français depuis agent.py).
Interprète les consignes en langage naturel libre et déclenche des commandes
validées via ExecuteurCommandes (compatible bras réel et DobotSimule).
"""

import json
import os
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.core.commandes import (
    CommandeArret,
    CommandeDeplacerVers,
    CommandeJogTemporise,
    CommandePince,
    CommandeRecalage,
    CommandeVentouse,
)

try:
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_core.tools import tool
    from langchain_ollama import ChatOllama
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode, tools_condition

    LANGGRAPH_DISPONIBLE = True
except ImportError:
    HumanMessage = None
    SystemMessage = None
    tool = None
    ChatOllama = None
    MemorySaver = None
    START = None
    MessagesState = None
    StateGraph = None
    ToolNode = None
    tools_condition = None
    LANGGRAPH_DISPONIBLE = False


# --- Schémas Pydantic des outils de l'agent ---

class EntreeRecalageRobot(BaseModel):
    """Aucune entrée requise : le recalage utilise la configuration du contrôleur."""
    pass


class EntreeDeplacementRobot(BaseModel):
    direction: Literal[
        "gauche", "droite", "avant", "arriere", "haut", "bas",
        "left", "right", "forward", "backward", "up", "down"
    ] = Field(
        description=(
            "Direction du déplacement articulaire : "
            "'gauche'/'left' (base gauche J1+), 'droite'/'right' (base droite J1-), "
            "'avant'/'forward' (bras avant J2+), 'arriere'/'backward' (bras arrière J2-), "
            "'haut'/'up' (avant-bras haut J3-), 'bas'/'down' (avant-bras bas J3+)."
        )
    )
    duree: float = Field(
        default=1.0,
        ge=0.2,
        le=3.0,
        description="Durée du mouvement en secondes (entre 0.2 et 3.0, défaut 1.0).",
    )


class EntreeDeplacementAbsolu(BaseModel):
    x: float = Field(..., description="Coordonnée X cartésienne en mm")
    y: float = Field(..., description="Coordonnée Y cartésienne en mm")
    z: float = Field(..., description="Coordonnée Z cartésienne en mm")
    r: float = Field(0.0, description="Orientation angulaire R en degrés")


class EntreeEffecteur(BaseModel):
    activer: bool = Field(..., description="True pour activer/fermer, False pour relâcher/ouvrir")


class ResultatActionRobot(BaseModel):
    succes: bool
    action: str
    message: str


PROMPT_SYSTEME = (
    "Tu es un assistant robotique pilotant un bras Dobot Magician.\n"
    "- Pour recaler, calibrer ou initialiser le bras : appelle `recaler_bras_robot`.\n"
    "- Pour déplacer le bras vers une direction (gauche, droite, avant, arriere, haut, bas) : "
    "appelle `deplacer_bras_robot`.\n"
    "- Pour aller à une position cartésienne précise (X, Y, Z) : appelle `deplacer_bras_vers`.\n"
    "- Pour fermer/ouvrir la pince : appelle `actionner_pince`.\n"
    "- Pour activer/couper la ventouse : appelle `actionner_ventouse`.\n"
    "- Pour un arrêt d'urgence : appelle `arreter_bras_robot`.\n"
    "- Si l'utilisateur demande plusieurs étapes (ex. 'va à gauche puis monte'), "
    "appelle l'outil correspondant dans l'ordre.\n"
    "- N'affirme jamais qu'une action a réussi si l'outil a renvoyé succes=false."
)


class AgentRobotIA:
    """
    Agent LangGraph + ChatOllama relié à ExecuteurCommandes.
    Gère gracieusement l'absence de dépendances LLM ou d'un serveur Ollama actif.
    """

    def __init__(
        self,
        executeur,
        modele: Optional[str] = None,
        url_base: Optional[str] = None,
        temperature: float = 0.0,
        usine_llm=None,
    ):
        self.executeur = executeur
        self.modele = modele or os.environ.get("OLLAMA_MODEL", "bras-robot:latest")
        self.url_base = url_base or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        self.temperature = float(temperature)
        self._usine_llm = usine_llm
        self._graphe = None
        self._actions_journal: List[Dict[str, Any]] = []

    def est_disponible(self) -> bool:
        """Indique si LangGraph et langchain-ollama sont disponibles (ou injectés)."""
        return LANGGRAPH_DISPONIBLE or (self._usine_llm is not None)

    def _soumettre_commande(self, cmd) -> str:
        """Exécute une commande validée via l'exécuteur et enregistre sa trace."""
        resultat = self.executeur.soumettre(cmd)
        succes = bool(resultat.get("ok", False))
        message = resultat.get("message", "")
        trace = cmd.model_dump(by_alias=False)
        self._actions_journal.append({
            "commande": trace,
            "ok": succes,
            "message": message,
        })
        return ResultatActionRobot(
            succes=succes,
            action=trace.get("action", "inconnue"),
            message=message,
        ).model_dump_json()

    def _construire_outils(self):
        """Construit la liste des outils LangChain liés à cet exécuteur."""
        if not LANGGRAPH_DISPONIBLE:
            return []

        @tool("recaler_bras_robot", args_schema=EntreeRecalageRobot)
        def recaler_bras_robot() -> str:
            """Recale / calibre / réinitialise le bras Dobot Magician à sa position HOME."""
            return self._soumettre_commande(CommandeRecalage())

        @tool("deplacer_bras_robot", args_schema=EntreeDeplacementRobot)
        def deplacer_bras_robot(
            direction: Literal[
                "gauche", "droite", "avant", "arriere", "haut", "bas",
                "left", "right", "forward", "backward", "up", "down"
            ],
            duree: float = 1.0,
        ) -> str:
            """Déplace le bras dans une direction pendant une courte durée puis s'arrête."""
            return self._soumettre_commande(CommandeJogTemporise(direction=direction, duree=duree))

        @tool("deplacer_bras_vers", args_schema=EntreeDeplacementAbsolu)
        def deplacer_bras_vers(x: float, y: float, z: float, r: float = 0.0) -> str:
            """Déplace le bras vers les coordonnées cartésiennes (X, Y, Z, R) en mm."""
            return self._soumettre_commande(CommandeDeplacerVers(x=x, y=y, z=z, r=r))

        @tool("actionner_pince", args_schema=EntreeEffecteur)
        def actionner_pince(activer: bool) -> str:
            """Ferme (True) ou ouvre (False) la pince du robot."""
            return self._soumettre_commande(CommandePince(activer=activer))

        @tool("actionner_ventouse", args_schema=EntreeEffecteur)
        def actionner_ventouse(activer: bool) -> str:
            """Active (True) ou désactive (False) la ventouse du robot."""
            return self._soumettre_commande(CommandeVentouse(activer=activer))

        @tool("arreter_bras_robot", args_schema=EntreeRecalageRobot)
        def arreter_bras_robot() -> str:
            """Déclenche immédiatement un arrêt d'urgence du bras robotisé."""
            return self._soumettre_commande(CommandeArret())

        return [
            recaler_bras_robot,
            deplacer_bras_robot,
            deplacer_bras_vers,
            actionner_pince,
            actionner_ventouse,
            arreter_bras_robot,
        ]

    def _obtenir_graphe(self):
        """Construit et met en cache le graphe LangGraph avec mémoire de session."""
        if self._graphe is not None:
            return self._graphe

        if not LANGGRAPH_DISPONIBLE:
            raise RuntimeError(
                "Les bibliothèques 'langgraph' et 'langchain-ollama' ne sont pas installées."
            )

        outils = self._construire_outils()
        if self._usine_llm is not None:
            llm_lie = self._usine_llm(outils)
        else:
            llm = ChatOllama(
                model=self.modele,
                base_url=self.url_base,
                temperature=self.temperature,
            )
            llm_lie = llm.bind_tools(outils)

        invite_systeme = SystemMessage(content=PROMPT_SYSTEME)

        def noeud_assistant(etat: MessagesState):
            reponse = llm_lie.invoke([invite_systeme, *etat["messages"]])
            return {"messages": [reponse]}

        graphe = StateGraph(MessagesState)
        graphe.add_node("assistant", noeud_assistant)
        graphe.add_node("tools", ToolNode(outils))
        graphe.add_edge(START, "assistant")
        graphe.add_conditional_edges("assistant", tools_condition)
        graphe.add_edge("tools", "assistant")

        self._graphe = graphe.compile(checkpointer=MemorySaver())
        return self._graphe

    def executer_requete(self, texte: str, id_session: str = "dobot-session-1") -> Dict[str, Any]:
        """
        Envoie une consigne en langage naturel à l'agent LangGraph/Ollama.
        Retourne un dictionnaire normalisé utilisable par /api/texte.
        """
        if not self.est_disponible():
            return {
                "ok": False,
                "message": (
                    "Consigne non reconnue par les règles simples et l'agent IA Ollama "
                    "(langgraph / langchain-ollama) n'est pas installé."
                ),
                "reponse": None,
                "actions_executees": [],
                "source": "agent_ia_indisponible",
            }

        self._actions_journal = []
        try:
            graphe = self._obtenir_graphe()
            resultat = graphe.invoke(
                {"messages": [HumanMessage(content=texte)]},
                config={"configurable": {"thread_id": id_session}},
            )
            dernier_msg = resultat["messages"][-1]
            contenu = getattr(dernier_msg, "content", str(dernier_msg))
            actions = list(self._actions_journal)
            toutes_ok = all(a.get("ok", False) for a in actions) if actions else True
            return {
                "ok": toutes_ok,
                "message": contenu or "Instruction traitée par l'agent IA.",
                "reponse": contenu,
                "actions_executees": actions,
                "source": "agent_ia",
            }
        except Exception as e:
            return {
                "ok": False,
                "message": f"Agent IA Ollama indisponible ({self.modele}) : {e}",
                "reponse": None,
                "actions_executees": list(self._actions_journal),
                "source": "agent_ia_erreur",
            }
