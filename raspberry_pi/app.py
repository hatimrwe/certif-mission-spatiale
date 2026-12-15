\
\
\
\
\
\
\


from __future__ import annotations

import argparse
from datetime import datetime
import json
import logging
import math
import os
import tempfile
import threading
import time
from typing import Any

from flask import Flask, current_app, jsonify, render_template, request

from physics import (
    ROLL_MAX_DEG,
    ROLL_MIN_DEG,
    SimulateurMission,
    valider_parametres,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "missions.json")
DB_PATH = os.environ.get("MISSION_DB_PATH", DEFAULT_DB_PATH)

FREQUENCE_SIM_HZ = 20.0
PAS_SIM_S = 1.0 / FREQUENCE_SIM_HZ

logger = logging.getLogger(__name__)


def _normaliser_historique(donnees: Any) -> dict[str, list[dict[str, Any]]]:

    if not isinstance(donnees, dict):
        return {"missions": []}
    missions = donnees.get("missions")
    return {"missions": list(missions) if isinstance(missions, list) else []}


def charger_historique(
    db_path: str | os.PathLike[str], db_lock: threading.Lock
) -> dict[str, list[dict[str, Any]]]:

    chemin = os.fspath(db_path)
    with db_lock:
        if not os.path.exists(chemin):
            return {"missions": []}
        with open(chemin, "r", encoding="utf-8") as fichier:
            contenu = fichier.read().strip()
            if not contenu:
                return {"missions": []}
            return _normaliser_historique(json.loads(contenu))


def sauvegarder_historique(
    donnees: dict[str, Any],
    db_path: str | os.PathLike[str],
    db_lock: threading.Lock,
) -> None:

    chemin = os.fspath(db_path)
    dossier = os.path.dirname(os.path.abspath(chemin))
    donnees_propres = _normaliser_historique(donnees)

    with db_lock:
        os.makedirs(dossier, exist_ok=True)
        fd, chemin_tmp = tempfile.mkstemp(
            prefix=".missions_tmp_", suffix=".json", dir=dossier
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fichier_tmp:
                json.dump(donnees_propres, fichier_tmp, indent=2, ensure_ascii=False)
                fichier_tmp.write("\n")
            os.replace(chemin_tmp, chemin)
        except Exception:
            if os.path.exists(chemin_tmp):
                os.remove(chemin_tmp)
            raise


class GestionnaireMission:


    def __init__(self, db_path: str | os.PathLike[str]) -> None:
        self.db_path = os.fspath(db_path)
        self.etat_lock = threading.Lock()
        self.db_lock = threading.Lock()
        self.simulateur = SimulateurMission()
        self._roll_cmd: float = 0.0
        self._thruster_cmd: bool = False
        self._ble_connecte: bool = False
        self._mission_enregistree: bool = False

    def definir_ble_connecte(self, connecte: bool) -> None:

        with self.etat_lock:
            self._ble_connecte = bool(connecte)

    def appliquer_commande(self, roll: float, thruster: bool) -> tuple[float, bool]:

        roll_val = max(ROLL_MIN_DEG, min(ROLL_MAX_DEG, float(roll)))
        thruster_val = bool(thruster)
        with self.etat_lock:
            self._roll_cmd = roll_val
            self._thruster_cmd = thruster_val
        return roll_val, thruster_val

    def demarrer_mission(
        self,
        parametres_dict: dict[str, Any] | None = None,
        cible_x: float | None = None,
    ) -> dict[str, Any]:

        parametres = valider_parametres(parametres_dict)
        with self.etat_lock:
            self._roll_cmd = 0.0
            self._thruster_cmd = False
            self._mission_enregistree = False
            self.simulateur.lancer(parametres=parametres, cible_x=cible_x)
            return self.simulateur.to_dict(ble_connecte=self._ble_connecte)

    def abandonner_mission(self) -> dict[str, Any] | None:

        entree_historique: dict[str, Any] | None = None
        with self.etat_lock:
            if not self.simulateur.abandonner():
                return None
            if not self._mission_enregistree:
                entree_historique = self._construire_entree_historique()
                self._mission_enregistree = True
            etat_dict = self.simulateur.to_dict(ble_connecte=self._ble_connecte)

        if entree_historique is not None:
            self._ajouter_entree_historique(entree_historique)
        return etat_dict

    def avancer_simulation(self, dt: float = PAS_SIM_S) -> dict[str, Any]:

        entree_historique: dict[str, Any] | None = None
        with self.etat_lock:
            etat_avant = self.simulateur.etat
            if etat_avant == "en_cours":
                self.simulateur.avancer_pas(dt, self._roll_cmd, self._thruster_cmd)
                if (
                    self.simulateur.etat in {"reussi", "echec", "abandon"}
                    and not self._mission_enregistree
                ):
                    entree_historique = self._construire_entree_historique()
                    self._mission_enregistree = True
            etat_dict = self.simulateur.to_dict(ble_connecte=self._ble_connecte)

        if entree_historique is not None:
            self._ajouter_entree_historique(entree_historique)
        return etat_dict

    def obtenir_etat(self) -> dict[str, Any]:

        with self.etat_lock:
            return self.simulateur.to_dict(ble_connecte=self._ble_connecte)

    def obtenir_historique(self) -> list[dict[str, Any]]:

        donnees = charger_historique(self.db_path, self.db_lock)
        return list(reversed(donnees["missions"]))

    def _construire_entree_historique(self) -> dict[str, Any]:

        s = self.simulateur
        return {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "etat": s.etat,
            "resultat": s.resultat,
            "score": s.score,
            "cible_x": round(s.cible_x, 2),
            "position_finale_x": round(s.x, 2),
            "vitesse_impact_vy": round(s.vy, 2),
            "carburant_restant": round(s.carburant, 2),
            "carburant_pct": round(s.carburant_pct(), 1),
            "duree_s": round(s.duree_s, 2),
            "parametres": s.parametres.to_dict(),
        }

    def _ajouter_entree_historique(self, entree: dict[str, Any]) -> None:

        with self.db_lock:
            if not os.path.exists(self.db_path):
                donnees = {"missions": []}
            else:
                with open(self.db_path, "r", encoding="utf-8") as fichier:
                    contenu = fichier.read().strip()
                    donnees = (
                        _normaliser_historique(json.loads(contenu))
                        if contenu
                        else {"missions": []}
                    )
            donnees["missions"].append(entree)

            dossier = os.path.dirname(os.path.abspath(self.db_path))
            os.makedirs(dossier, exist_ok=True)
            fd, chemin_tmp = tempfile.mkstemp(
                prefix=".missions_tmp_", suffix=".json", dir=dossier
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fichier_tmp:
                    json.dump(donnees, fichier_tmp, indent=2, ensure_ascii=False)
                    fichier_tmp.write("\n")
                os.replace(chemin_tmp, self.db_path)
            except Exception:
                if os.path.exists(chemin_tmp):
                    os.remove(chemin_tmp)
                raise


def _lancer_thread_simulation(
    gestionnaire: GestionnaireMission, stop_event: threading.Event
) -> threading.Thread:


    def _boucle() -> None:
        prochain_tick = time.monotonic()
        while not stop_event.is_set():
            prochain_tick += PAS_SIM_S
            try:
                gestionnaire.avancer_simulation(PAS_SIM_S)
            except Exception as exc:
                logger.exception("Erreur dans la boucle de simulation : %s", exc)
            attente = prochain_tick - time.monotonic()
            if attente > 0:
                stop_event.wait(attente)
            else:
                prochain_tick = time.monotonic()

    thread = threading.Thread(
        target=_boucle, name="mission-physics-20hz", daemon=True
    )
    thread.start()
    return thread


def create_app(
    db_path: str | os.PathLike[str] | None = None,
    start_sim_thread: bool = False,
) -> Flask:

    flask_app = Flask(__name__)
    chemin_db = os.fspath(db_path) if db_path is not None else DB_PATH
    gestionnaire = GestionnaireMission(chemin_db)
    stop_event = threading.Event()

    flask_app.config["DB_PATH"] = chemin_db
    flask_app.config["GESTIONNAIRE"] = gestionnaire
    flask_app.config["SIM_STOP_EVENT"] = stop_event

    if start_sim_thread:
        flask_app.config["SIM_THREAD"] = _lancer_thread_simulation(
            gestionnaire, stop_event
        )

    @flask_app.route("/", methods=["GET"])
    def index() -> str:

        etat = current_app.config["GESTIONNAIRE"].obtenir_etat()
        return render_template("index.html", etat_initial=etat)

    @flask_app.route("/api/etat", methods=["GET"])
    def api_etat() -> Any:

        return jsonify(current_app.config["GESTIONNAIRE"].obtenir_etat()), 200

    @flask_app.route("/api/demarrer", methods=["POST"])
    def api_demarrer() -> Any:

        payload = request.get_json(silent=True)
        if payload is None and request.data:
            return jsonify({"erreur": "Corps JSON invalide."}), 400
        try:
            etat = current_app.config["GESTIONNAIRE"].demarrer_mission(payload or {})
        except ValueError as exc:
            return jsonify({"erreur": str(exc)}), 400
        return jsonify(etat), 200

    @flask_app.route("/api/abandonner", methods=["POST"])
    def api_abandonner() -> Any:

        etat = current_app.config["GESTIONNAIRE"].abandonner_mission()
        if etat is None:
            return (
                jsonify({"erreur": "Aucune mission en cours à abandonner."}),
                400,
            )
        return jsonify(etat), 200

    @flask_app.route("/api/commande", methods=["POST"])
    def api_commande() -> Any:

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"erreur": "Objet JSON requis (roll, thruster)."}), 400

        try:
            roll = float(payload.get("roll", 0.0))
        except (TypeError, ValueError):
            return jsonify({"erreur": "Valeur 'roll' invalide."}), 400

        if not math.isfinite(roll):
            return jsonify({"erreur": "Valeur 'roll' non finie."}), 400

        thruster_brut = payload.get("thruster", False)
        if isinstance(thruster_brut, bool):
            thruster = thruster_brut
        elif isinstance(thruster_brut, (int, float)):
            thruster = bool(thruster_brut)
        elif isinstance(thruster_brut, str):
            thruster = thruster_brut.strip().lower() in {"1", "true", "on", "oui"}
        else:
            return jsonify({"erreur": "Valeur 'thruster' invalide."}), 400

        roll_applique, thruster_applique = current_app.config[
            "GESTIONNAIRE"
        ].appliquer_commande(roll, thruster)
        return (
            jsonify({"roll": roll_applique, "thruster": thruster_applique}),
            200,
        )

    @flask_app.route("/api/historique", methods=["GET"])
    def api_historique() -> Any:

        missions = current_app.config["GESTIONNAIRE"].obtenir_historique()
        return jsonify({"missions": missions}), 200

    return flask_app


def _lancer_thread_ble(gestionnaire: GestionnaireMission) -> threading.Thread | None:

    try:
        from ble_mission_service import demarrer_service_ble_sync
    except Exception as exc:
        logger.warning(
            "Impossible de charger ble_mission_service (%s) — mode web uniquement.",
            exc,
        )
        return None

    def _cible() -> None:
        try:
            demarrer_service_ble_sync(gestionnaire)
        except Exception as exc:
            logger.warning("Service BLE arrêté (%s).", exc)

    thread = threading.Thread(
        target=_cible, name="mission-ble-client", daemon=True
    )
    thread.start()
    return thread


app = create_app(start_sim_thread=False)


def main() -> None:

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Serveur Mission Spatiale (Raspberry Pi) - 420-555-AL-A26"
    )
    parser.add_argument("--host", default="0.0.0.0", help="Adresse HTTP d'écoute")
    parser.add_argument("--port", type=int, default=5000, help="Port HTTP (5000)")
    parser.add_argument(
        "--with-ble",
        action="store_true",
        help="Active le client BLE (bleak) vers MissionSpatiale_ESP32",
    )
    parser.add_argument("--debug", action="store_true", help="Mode debug Flask")
    args = parser.parse_args()

    serveur_app = create_app(db_path=DB_PATH, start_sim_thread=True)

    activer_ble = args.with_ble or os.environ.get(
        "MISSION_ENABLE_BLE", ""
    ).strip().lower() in {"1", "true", "oui", "yes"}

    if activer_ble and (
        not args.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    ):
        logger.info("Démarrage du client BLE MissionSpatiale_ESP32...")
        _lancer_thread_ble(serveur_app.config["GESTIONNAIRE"])

    serveur_app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
