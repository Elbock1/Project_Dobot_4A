"""
app/core/commandes.py
Schémas Pydantic du contrat commun de commande robotique en français.
Tous les modes d'interaction (manette, texte, voix, gestes, vision) produisent
l'une de ces structures validées avant toute exécution matérielle.
"""

from typing import Literal, Optional, Union, Dict, Any, List, Tuple
import re
import unicodedata
from pydantic import BaseModel, Field, ConfigDict, model_validator


class SpecificationObjet(BaseModel):
    """Spécification d'un objet cible (pour prise/dépose ou tri)."""
    model_config = ConfigDict(populate_by_name=True)

    forme: Optional[str] = Field(None, alias="shape", description="Forme géométrique (ex: cube, cylindre, pyramide)")
    couleur: Optional[str] = Field(None, alias="color", description="Couleur (ex: rouge, vert, bleu, jaune)")

    @property
    def shape(self) -> Optional[str]:
        return self.forme

    @shape.setter
    def shape(self, valeur: Optional[str]):
        self.forme = valeur

    @property
    def color(self) -> Optional[str]:
        return self.couleur

    @color.setter
    def color(self, valeur: Optional[str]):
        self.couleur = valeur


# Alias de compatibilité
ObjectSpec = SpecificationObjet


# --- Modèles de Commandes Normalisées ---

class CommandeDeplacerVers(BaseModel):
    """Commande de déplacement cartésien absolu vers des coordonnées (X, Y, Z, R)."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["move_to", "deplacer_vers"] = "move_to"
    x: float = Field(..., description="Coordonnée X cartésienne en mm")
    y: float = Field(..., description="Coordonnée Y cartésienne en mm")
    z: float = Field(..., description="Coordonnée Z cartésienne en mm")
    r: float = Field(0.0, description="Orientation angulaire R en degrés")


class CommandeDeplacerRelatif(BaseModel):
    """Commande de déplacement pas-à-pas relatif selon un axe cartésien."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["move_rel", "deplacer_relatif"] = "move_rel"
    axe: Literal["X", "Y", "Z", "R"] = Field(..., alias="axis", description="Axe relatif")
    pas: float = Field(..., alias="step", description="Pas en mm (ou degrés pour R)")

    @property
    def axis(self) -> str:
        return self.axe

    @axis.setter
    def axis(self, valeur: str):
        self.axe = valeur

    @property
    def step(self) -> float:
        return self.pas

    @step.setter
    def step(self, valeur: float):
        self.pas = valeur


class CommandeJog(BaseModel):
    """Commande de déplacement continu (JOG)."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["jog"] = "jog"
    axe: str = Field(..., alias="axis", description="Axe cartésien ou articulaire (X, Y, Z, R, J1, J2, J3, J4)")
    direction: float = Field(1.0, description="Sens de déplacement (+1 ou -1)")

    @property
    def axis(self) -> str:
        return self.axe

    @axis.setter
    def axis(self, valeur: str):
        self.axe = valeur


class CommandeJogTemporise(BaseModel):
    """Commande de déplacement JOG directionnel pendant une durée définie (en secondes)."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["jog_duree", "jog_timed"] = "jog_duree"
    direction: Literal[
        "gauche", "droite", "avant", "arriere", "haut", "bas",
        "left", "right", "forward", "backward", "up", "down"
    ] = Field(..., description="Direction du mouvement articulaire")
    duree: float = Field(1.0, alias="duration", ge=0.2, le=3.0, description="Durée du mouvement (0.2 à 3.0 s)")

    @property
    def duration(self) -> float:
        return self.duree

    @duration.setter
    def duration(self, valeur: float):
        self.duree = float(valeur)


class CommandePrendreDeposer(BaseModel):
    """Commande de saisie et dépose d'un objet vers un bac de destination."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["pick_place", "prendre_deposer"] = "pick_place"
    objet: SpecificationObjet = Field(..., alias="object", description="Objet à saisir")
    destination: str = Field(..., description="Identifiant du bac de dépose (ex: bac_1, bac_2)")

    @property
    def object(self) -> SpecificationObjet:
        return self.objet

    @object.setter
    def object(self, valeur: SpecificationObjet):
        self.objet = valeur


class CommandeTrierTout(BaseModel):
    """Commande de tri automatique de tous les objets selon une règle."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["sort_all", "trier_tout"] = "sort_all"
    regle: Literal["by_color", "by_shape", "par_couleur", "par_forme"] = Field(
        "by_color", alias="rule", description="Règle de tri"
    )

    @property
    def rule(self) -> str:
        if self.regle in ("by_color", "par_couleur"):
            return "by_color"
        return "by_shape"

    @rule.setter
    def rule(self, valeur: str):
        self.regle = valeur


class CommandePince(BaseModel):
    """Commande d'actionnement de la pince préhensile (fermer, ouvrir ou désactiver)."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["gripper", "pince"] = "gripper"
    activer: bool = Field(False, alias="on", description="True = fermer la pince, False = ouvrir ou désactiver")
    mode: Optional[Literal["fermer", "ouvrir", "desactiver", "close", "open", "disable"]] = Field(
        None,
        description="Mode explicite de la pince : fermer, ouvrir ou desactiver"
    )

    @model_validator(mode="after")
    def _synchroniser_mode(self):
        if self.mode is None:
            self.mode = "fermer" if self.activer else "ouvrir"
        elif self.mode in ("fermer", "close"):
            self.activer = True
        else:
            self.activer = False
        return self

    @property
    def on(self) -> bool:
        return self.activer

    @on.setter
    def on(self, valeur: bool):
        self.activer = valeur


class CommandeVentouse(BaseModel):
    """Commande d'actionnement de la ventouse pneumatique."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["suction", "ventouse"] = "suction"
    activer: bool = Field(..., alias="on", description="True = activer l'aspiration, False = relâcher")

    @property
    def on(self) -> bool:
        return self.activer

    @on.setter
    def on(self, valeur: bool):
        self.activer = valeur


class CommandeRecalage(BaseModel):
    """Commande de retour à l'origine (recalage / homing)."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["home", "recalage"] = "home"


class CommandeArret(BaseModel):
    """Commande d'arrêt d'urgence prioritaire."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["stop", "arret"] = "stop"


class CommandeClarification(BaseModel):
    """Demande d'éclaircissement à l'utilisateur."""
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["clarify", "clarifier"] = "clarify"
    question: str = Field(..., description="Demande de précision posée à l'utilisateur")


# Type Union regroupant toutes les commandes supportées
TypeCommande = Union[
    CommandeDeplacerVers,
    CommandeDeplacerRelatif,
    CommandeJog,
    CommandeJogTemporise,
    CommandePrendreDeposer,
    CommandeTrierTout,
    CommandePince,
    CommandeVentouse,
    CommandeRecalage,
    CommandeArret,
    CommandeClarification
]


# Alias de compatibilité anglais
MoveToCommand = CommandeDeplacerVers
MoveRelCommand = CommandeDeplacerRelatif
JogCommand = CommandeJog
TimedJogCommand = CommandeJogTemporise
PickPlaceCommand = CommandePrendreDeposer
SortAllCommand = CommandeTrierTout
GripperCommand = CommandePince
SuctionCommand = CommandeVentouse
HomeCommand = CommandeRecalage
StopCommand = CommandeArret
ClarifyCommand = CommandeClarification
CommandType = TypeCommande


def analyser_dictionnaire_commande(donnees: Dict[str, Any]) -> TypeCommande:
    """
    Parse et valide un dictionnaire JSON brut vers le modèle Pydantic approprié.
    Supporte les actions en français et en anglais.
    """
    action = donnees.get("action")
    correspondances = {
        # Français
        "deplacer_vers": CommandeDeplacerVers,
        "deplacer_relatif": CommandeDeplacerRelatif,
        "jog": CommandeJog,
        "jog_duree": CommandeJogTemporise,
        "prendre_deposer": CommandePrendreDeposer,
        "trier_tout": CommandeTrierTout,
        "pince": CommandePince,
        "ventouse": CommandeVentouse,
        "recalage": CommandeRecalage,
        "arret": CommandeArret,
        "clarifier": CommandeClarification,
        # Anglais (rétrocompatibilité)
        "move_to": CommandeDeplacerVers,
        "move_rel": CommandeDeplacerRelatif,
        "jog_timed": CommandeJogTemporise,
        "pick_place": CommandePrendreDeposer,
        "sort_all": CommandeTrierTout,
        "gripper": CommandePince,
        "suction": CommandeVentouse,
        "home": CommandeRecalage,
        "stop": CommandeArret,
        "clarify": CommandeClarification,
    }
    classe_commande = correspondances.get(action)
    if not classe_commande:
        raise ValueError(f"Action inconnue ou non supportée : '{action}'")
    return classe_commande(**donnees)


# Alias rétrocompatible
parse_command_dict = analyser_dictionnaire_commande


# ------------------------------------------------------------------ PARSER À RÈGLES (Texte vers JSON)

def _normaliser_texte(texte: str) -> str:
    t = unicodedata.normalize("NFD", texte.strip().lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _verifier_arret_prioritaire(t: str) -> Tuple[bool, Optional[re.Match]]:
    ventouse_off = (
        re.search(r"\b(arrete|arreter|coupe|desactive|relache|eteins)\s+(la\s+)?(ventouse|suction)\b", t)
        or re.search(r"\bventouse\s+(off|0)\b", t)
    )
    pince_off = (
        re.search(r"\b(arrete|arreter|coupe|desactive|relache|lache|eteins)\s+(la\s+)?(pince|gripper)\b", t)
        or re.search(r"\bpince\s+(off|0)\b", t)
    )
    reste = t.replace(ventouse_off.group(0), " ") if ventouse_off else t
    reste = reste.replace(pince_off.group(0), " ") if pince_off else reste
    est_arret = bool(re.search(r"\b(stop|arret|arrete|arreter|urgence|bloque)\b", reste))
    return est_arret, ventouse_off


def _analyser_clause_texte(t: str, ventouse_off: Optional[re.Match] = None) -> Optional[TypeCommande]:
    """Analyse une clause textuelle unique (sans séparateur de séquence)."""
    if ventouse_off:
        return CommandeVentouse(activer=False)

    # Home / Recalage
    if re.search(r"\b(home|recalage|recale|recaler|origine|initialise|initialiser|reinitialise|reinitialiser|maison)\b", t):
        return CommandeRecalage()

    # Pince (3 états : désactiver, ouvrir, fermer)
    if re.search(r"\b(desactive|desactiver|coupe|couper|arrete|arreter|eteins|eteindre)\b.*\b(pince|gripper)\b", t) or re.search(r"\bpince\s+(off|0|desactive|desactivee)\b", t):
        return CommandePince(mode="desactiver", activer=False)
    if re.search(r"\b(ouvre|ouvrir|relache|relacher|lache|lacher)\b.*\b(pince|gripper)\b", t) or re.search(r"\bpince\s+(ouvre|ouverte|open)\b", t):
        return CommandePince(mode="ouvrir", activer=False)
    if re.search(r"\b(ferme|fermer|serre|serrer|active|activer|attrape|attraper|prends|prendre)\b.*\b(pince|gripper)\b", t) or re.search(r"\bpince\s+(on|1|ferme|fermee|active|activee|close)\b", t):
        return CommandePince(mode="fermer", activer=True)

    # Ventouse
    if re.search(r"\b(active|activer|aspire|aspirer|allume|allumer)\b.*\b(ventouse|suction|aspiration)\b", t) or re.search(r"\bventouse\s+(on|1)\b", t):
        return CommandeVentouse(activer=True)

    # Déplacement absolu : "va à X 150 Y 50 Z 20", "x=150, y=50, z=20" ou "va à 150 50 20"
    nombre = r"\s*[:=]?\s*([+-]?\d+(?:\.\d+)?)"
    m_abs = re.search(rf"x{nombre}[\s,;]*y{nombre}[\s,;]*z{nombre}", t)
    if m_abs:
        x, y, z = m_abs.groups()
        return CommandeDeplacerVers(x=float(x), y=float(y), z=float(z), r=0.0)
    m_abs_coords = re.search(r"\b(?:va\s+a|aller\s+a|deplace(?:\s+vers)?|position)\s+([+-]?\d+(?:\.\d+)?)[\s,;]+([+-]?\d+(?:\.\d+)?)[\s,;]+([+-]?\d+(?:\.\d+)?)\b", t)
    if m_abs_coords:
        x, y, z = m_abs_coords.groups()
        return CommandeDeplacerVers(x=float(x), y=float(y), z=float(z), r=0.0)

    # Extraction d'une éventuelle durée ("pendant 1 seconde", "1 seconde", "1.5 s") avant les pas en mm
    m_duree = (
        re.search(r"\b(?:pendant\s+)?(\d+(?:\.\d+)?)\s*(?:s|sec|secondes?)\b", t)
        or re.search(r"\bpendant\s+(\d+(?:\.\d+)?)\b", t)
    )
    duree_jog = max(0.2, min(3.0, float(m_duree.group(1)))) if m_duree else 1.0
    t_sans_duree = (t[:m_duree.start()] + " " + t[m_duree.end():]).strip() if m_duree else t

    # Déplacement relatif avec distance : "monte de 20", "avance de 15", "va à gauche de 20"
    regles_relatives = [
        (r"\b(monte|monter|haut|leve|lever|remonte|remonter)\b.*?(?:de\s+)?([+-]?\d+(?:\.\d+)?)", "Z", 1.0),
        (r"\b(descends|descend|descendre|bas|baisse|baisser)\b.*?(?:de\s+)?([+-]?\d+(?:\.\d+)?)", "Z", -1.0),
        (r"\b(avance|avancer|avant|forward)\b.*?(?:de\s+)?([+-]?\d+(?:\.\d+)?)", "X", 1.0),
        (r"\b(recule|reculer|arriere|backward)\b.*?(?:de\s+)?([+-]?\d+(?:\.\d+)?)", "X", -1.0),
        (r"\b(gauche|left)\b.*?(?:de\s+)?([+-]?\d+(?:\.\d+)?)", "Y", 1.0),
        (r"\b(droite|right)\b.*?(?:de\s+)?([+-]?\d+(?:\.\d+)?)", "Y", -1.0),
    ]
    for motif, axe, signe in regles_relatives:
        m_rel = re.search(motif, t_sans_duree)
        if m_rel:
            return CommandeDeplacerRelatif(axe=axe, pas=signe * abs(float(m_rel.group(2))))

    # Tri global
    if re.search(r"\b(trie|trier|tri|sort)\b", t):
        regle = "by_shape" if ("forme" in t or "shape" in t) else "by_color"
        return CommandeTrierTout(regle=regle)

    # Prise & dépôt : "mets le cube rouge dans le bac 1"
    m_bac = re.search(r"\b(prends?|mets?|place|deplace)\b.*\b(bac)[\s_]*(\d+)", t)
    if m_bac:
        forme = re.search(r"\b(cube|cylindre|pyramide)\b", t)
        couleur = re.search(r"\b(rouge|vert|bleu|jaune)\b", t)
        return CommandePrendreDeposer(
            objet=SpecificationObjet(forme=forme.group(1) if forme else None,
                                     couleur=couleur.group(1) if couleur else None),
            destination=f"bac_{m_bac.group(3)}"
        )

    # Déplacement directionnel sans distance (JOG temporisé) : "va à gauche", "avance", "en haut"...
    # On laisse l'agent IA gérer les adverbes qualitatifs (ex: "doucement", "lentement", "vite")
    if not re.search(r"\b(doucement|lentement|vite|rapidement)\b", t_sans_duree):
        regles_jog = [
            (r"\b(gauche|left)\b", "gauche"),
            (r"\b(droite|right)\b", "droite"),
            (r"\b(avance|avancer|avant|forward)\b", "avant"),
            (r"\b(recule|reculer|arriere|backward)\b", "arriere"),
            (r"\b(monte|monter|leve|lever|remonte|remonter|haut|up)\b", "haut"),
            (r"\b(descends|descend|descendre|baisse|baisser|bas|down)\b", "bas"),
        ]
        for motif, direction in regles_jog:
            if re.search(motif, t_sans_duree):
                return CommandeJogTemporise(direction=direction, duree=duree_jog)

    return None


def analyser_regles_texte(texte: str) -> Optional[TypeCommande]:
    """
    Parser à règles déterministe (Regex) pour les ordres textuels simples en français et anglais.
    Fournit une exécution instantanée, fiable et hors-ligne.
    """
    t = _normaliser_texte(texte)
    compose = re.search(r"\b(puis|ensuite|apres|et)\b", t)

    est_arret, ventouse_off = _verifier_arret_prioritaire(t)
    if est_arret:
        return CommandeArret()

    # Phrase à plusieurs actions : on laisse analyser_sequence_texte ou l'agent IA s'en charger
    if compose:
        return None

    return _analyser_clause_texte(t, ventouse_off=ventouse_off)


def analyser_sequence_texte(texte: str) -> Optional[List[TypeCommande]]:
    """
    Décompose une instruction en plusieurs étapes séparées par des connecteurs
    (', ', ';', 'puis', 'ensuite', 'après', 'pour finir', 'enfin', 'et')
    lorsque chaque étape est reconnue par les règles déterministes.
    """
    cmd_simple = analyser_regles_texte(texte)
    if cmd_simple is not None:
        return [cmd_simple]

    t = _normaliser_texte(texte)
    est_arret, _ = _verifier_arret_prioritaire(t)
    if est_arret:
        return [CommandeArret()]

    segments = re.split(
        r"\s*(?:,|;|\b(?:et\s+pour\s+finir|pour\s+finir|puis|ensuite|apres|enfin|et)\b)\s*",
        t,
    )
    segments = [s.strip() for s in segments if s and s.strip()]
    if not segments:
        return None

    commandes_seq: List[TypeCommande] = []
    for seg in segments:
        _, seg_ventouse_off = _verifier_arret_prioritaire(seg)
        cmd = _analyser_clause_texte(seg, ventouse_off=seg_ventouse_off)
        if cmd is None:
            return None
        commandes_seq.append(cmd)

    return commandes_seq or None


# Alias rétrocompatible
parse_text_rules = analyser_regles_texte

