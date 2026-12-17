"""
app/voice/stt.py
Service de transcription vocale (Speech-to-Text) pour la commande vocale du Dobot.
Prend en charge les transcriptions directes du navigateur (Web Speech API) ainsi que
la transcription locale de fichiers audio si faster-whisper ou SpeechRecognition est installé.
"""

import io
import os
import tempfile
from typing import Optional, Tuple

try:
    import speech_recognition as sr  # type: ignore
except ImportError:
    sr = None

try:
    from faster_whisper import WhisperModel  # type: ignore
except ImportError:
    WhisperModel = None


class ServiceVocal:
    """Service de transcription audio -> texte français."""

    def __init__(self, langue: str = "fr-FR", modele_whisper: str = "base"):
        self.langue = langue
        self.modele_whisper = modele_whisper
        self._whisper = None

    def moteur_serveur_disponible(self) -> bool:
        """Indique si un moteur STT Python côté serveur est disponible."""
        return (WhisperModel is not None) or (sr is not None)

    def transcrire_octets_audio(self, octets_audio: bytes, suffixe: str = ".wav") -> Tuple[bool, Optional[str], str]:
        """
        Tente de transcrire un buffer audio en texte français.
        Retourne (succes, texte_transcrit, message_info).
        """
        if not octets_audio:
            return False, None, "Flux audio vide."

        # 1. Repli local hors-ligne avec faster-whisper si installé
        if WhisperModel is not None:
            chemin_tmp = None
            try:
                if self._whisper is None:
                    self._whisper = WhisperModel(self.modele_whisper, device="cpu", compute_type="int8")
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffixe) as tmp:
                    tmp.write(octets_audio)
                    chemin_tmp = tmp.name
                segments, _ = self._whisper.transcribe(chemin_tmp, language="fr")
                texte = " ".join(s.text.strip() for s in segments).strip()
                if texte:
                    return True, texte, "Transcription Whisper locale réussie."
                return False, None, "Aucune parole détectée dans l'audio."
            except Exception as e:
                return False, None, f"Erreur transcription Whisper : {e}"
            finally:
                if chemin_tmp and os.path.exists(chemin_tmp):
                    try:
                        os.remove(chemin_tmp)
                    except OSError:
                        pass

        # 2. Repli avec SpeechRecognition sur WAV si installé
        if sr is not None:
            try:
                reconnaisseur = sr.Recognizer()
                with sr.AudioFile(io.BytesIO(octets_audio)) as source:
                    audio = reconnaisseur.record(source)
                texte = reconnaisseur.recognize_google(audio, language=self.langue)
                if texte:
                    return True, texte.strip(), "Transcription SpeechRecognition réussie."
                return False, None, "Aucune parole détectée."
            except Exception as e:
                return False, None, f"Erreur SpeechRecognition : {e}"

        return (
            False,
            None,
            "Aucun moteur STT serveur installé (faster-whisper / SpeechRecognition). "
            "Utilisez la reconnaissance vocale du navigateur (Chrome/Edge) ou envoyez la transcription JSON.",
        )
