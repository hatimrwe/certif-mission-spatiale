\
\
\
\
\
\


from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import random
from typing import Any

ZONE_X_MIN = -50.0
ZONE_X_MAX = 50.0
CIBLE_X_MIN = -30.0
CIBLE_X_MAX = 30.0
ROLL_MIN_DEG = -60.0
ROLL_MAX_DEG = 60.0
CONSO_CARBURANT_PAR_SEC = 14.0

ETATS_CHAR = {
    "inactif": "I",
    "en_cours": "R",
    "reussi": "W",
    "echec": "L",
    "abandon": "A",
}


@dataclass(frozen=True)
class ParametresMission:


    gravite: float = 1.6
    poussee_max: float = 9.0
    v_ascension_max: float = 8.0
    v_descente_max: float = 12.0
    v_laterale_max: float = 10.0
    carburant_initial: float = 200.0
    hauteur_depart: float = 60.0
    vitesse_seuil_atterrissage: float = 5.0
    taux_ralentissement_horiz: float = 0.6

    @property
    def hauteur_max(self) -> float:

        return max(self.hauteur_depart + 40.0, 140.0)

    def to_dict(self) -> dict[str, float]:

        donnees = asdict(self)
        donnees["hauteur_max"] = self.hauteur_max
        donnees["conso_carburant"] = CONSO_CARBURANT_PAR_SEC
        return donnees


def valider_parametres(donnees: dict[str, Any] | None = None) -> ParametresMission:

    brut = donnees or {}
    if not isinstance(brut, dict):
        raise ValueError("Les paramètres doivent être un objet JSON.")

    def _lire_float(cle: str, defaut: float, min_val: float, max_val: float) -> float:
        valeur = brut.get(cle, defaut)
        if valeur is None or valeur == "":
            valeur = defaut
        try:
            nombre = float(valeur)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Paramètre '{cle}' invalide.") from exc
        if not math.isfinite(nombre) or nombre < min_val or nombre > max_val:
            raise ValueError(
                f"Paramètre '{cle}' hors plage [{min_val}, {max_val}]."
            )
        return nombre

    return ParametresMission(
        gravite=_lire_float("gravite", 1.6, 0.5, 15.0),
        poussee_max=_lire_float("poussee_max", 9.0, 1.0, 30.0),
        v_ascension_max=_lire_float("v_ascension_max", 8.0, 1.0, 40.0),
        v_descente_max=_lire_float("v_descente_max", 12.0, 1.0, 40.0),
        v_laterale_max=_lire_float("v_laterale_max", 10.0, 1.0, 40.0),
        carburant_initial=_lire_float("carburant_initial", 200.0, 1.0, 1000.0),
        hauteur_depart=_lire_float("hauteur_depart", 60.0, 10.0, 400.0),
        vitesse_seuil_atterrissage=_lire_float(
            "vitesse_seuil_atterrissage", 5.0, 0.5, 15.0
        ),
        taux_ralentissement_horiz=_lire_float(
            "taux_ralentissement_horiz", 0.6, 0.0, 10.0
        ),
    )


def _clamp(valeur: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, valeur))


class SimulateurMission:


    def __init__(self, parametres: ParametresMission | None = None) -> None:
        self.parametres: ParametresMission = parametres or ParametresMission()
        self.etat: str = "inactif"
        self.x: float = 0.0
        self.y: float = self.parametres.hauteur_depart
        self.vx: float = 0.0
        self.vy: float = 0.0
        self.roll: float = 0.0
        self.thruster: bool = False
        self.carburant: float = self.parametres.carburant_initial
        self.cible_x: float = 0.0
        self.trajectoire: list[list[float]] = [
            [round(self.x, 2), round(self.y, 2)]
        ]
        self.resultat: str = "En attente de lancement"
        self.score: float | None = None
        self.duree_s: float = 0.0
        self._dernier_point_echantillon: tuple[float, float] = (self.x, self.y)
        self._compteur_echantillon: int = 0

    def lancer(
        self,
        parametres: ParametresMission | None = None,
        cible_x: float | None = None,
    ) -> None:

        if parametres is not None:
            self.parametres = parametres

        if cible_x is None:
            self.cible_x = round(random.uniform(CIBLE_X_MIN, CIBLE_X_MAX), 2)
        else:
            self.cible_x = round(_clamp(float(cible_x), CIBLE_X_MIN, CIBLE_X_MAX), 2)

        self.etat = "en_cours"
        self.x = 0.0
        self.y = self.parametres.hauteur_depart
        self.vx = 0.0
        self.vy = 0.0
        self.roll = 0.0
        self.thruster = False
        self.carburant = self.parametres.carburant_initial
        self.trajectoire = [[0.0, round(self.y, 2)]]
        self._dernier_point_echantillon = (self.x, self.y)
        self._compteur_echantillon = 0
        self.resultat = "Mission en cours"
        self.score = None
        self.duree_s = 0.0

    def abandonner(self) -> bool:

        if self.etat != "en_cours":
            return False
        self.etat = "abandon"
        self.thruster = False
        self.resultat = "Abandonnee par l'operateur"
        self.score = None
        self._ajouter_point_trajectoire(force=True)
        return True

    def _ajouter_point_trajectoire(self, force: bool = False) -> None:

        self._compteur_echantillon += 1
        dx = abs(self.x - self._dernier_point_echantillon[0])
        dy = abs(self.y - self._dernier_point_echantillon[1])
        if force or self._compteur_echantillon >= 2 or dx >= 0.25 or dy >= 0.25:
            point = [round(self.x, 2), round(self.y, 2)]
            if not self.trajectoire or self.trajectoire[-1] != point:
                self.trajectoire.append(point)
            self._dernier_point_echantillon = (self.x, self.y)
            self._compteur_echantillon = 0

    def avancer_pas(self, dt: float, roll: float, thruster: bool) -> None:

        if self.etat != "en_cours" or dt <= 0.0:
            return

        p = self.parametres
        roll_brut = float(roll) if math.isfinite(float(roll)) else 0.0
        self.roll = _clamp(roll_brut, ROLL_MIN_DEG, ROLL_MAX_DEG)
        self.thruster = bool(thruster)
        self.duree_s += dt

        angle_rad = math.radians(self.roll)
        propulsion_active = self.thruster and self.carburant > 0.0

        if propulsion_active:
            ax = p.poussee_max * math.sin(angle_rad)
            ay = p.poussee_max * math.cos(angle_rad) - p.gravite
            self.carburant = max(
                0.0, self.carburant - CONSO_CARBURANT_PAR_SEC * dt
            )
        else:
            ax = 0.0
            ay = -p.gravite

        self.vx += ax * dt
        self.vy += ay * dt


        if p.taux_ralentissement_horiz > 0.0:
            frein = p.taux_ralentissement_horiz * dt
            if self.vx > 0.0:
                self.vx = max(0.0, self.vx - frein)
            elif self.vx < 0.0:
                self.vx = min(0.0, self.vx + frein)

        self.vx = _clamp(self.vx, -p.v_laterale_max, p.v_laterale_max)
        self.vy = _clamp(self.vy, -p.v_descente_max, p.v_ascension_max)

        self.x += self.vx * dt
        self.y += self.vy * dt


        if self.x < ZONE_X_MIN or self.x > ZONE_X_MAX or self.y > p.hauteur_max:
            self.etat = "echec"
            self.thruster = False
            self.resultat = "Sortie de la zone d'operation"
            self.score = None
            self._ajouter_point_trajectoire(force=True)
            return

        if self.y <= 0.0:
            self.y = 0.0
            self.thruster = False
            if abs(self.vy) <= p.vitesse_seuil_atterrissage:
                self.etat = "reussi"
                self.score = round(abs(self.x - self.cible_x), 2)
                self.resultat = "Atterrissage reussi"
            else:
                self.etat = "echec"
                self.score = None
                self.resultat = "Vitesse d'atterrissage excessive"
            self._ajouter_point_trajectoire(force=True)
            return

        self._ajouter_point_trajectoire(force=False)

    def calculer_danger(self) -> int:

        if self.etat in {"inactif", "reussi", "abandon"}:
            return 0
        if self.etat == "echec":
            return 1

        p = self.parametres
        if (
            self.vy < -p.vitesse_seuil_atterrissage and self.y < 25.0
        ) or abs(self.vy) > p.vitesse_seuil_atterrissage * 1.4:
            return 1

        carburant_ratio = (
            self.carburant / p.carburant_initial
            if p.carburant_initial > 0.0
            else 0.0
        )
        if carburant_ratio <= 0.20:
            return 2

        if abs(self.x) > 38.0 or self.y > p.hauteur_max - 15.0:
            return 3

        return 0

    def carburant_pct(self) -> float:

        if self.parametres.carburant_initial <= 0.0:
            return 0.0
        return _clamp(
            (self.carburant / self.parametres.carburant_initial) * 100.0,
            0.0,
            100.0,
        )

    def to_dict(self, ble_connecte: bool = False) -> dict[str, Any]:

        return {
            "etat": self.etat,
            "etat_char": ETATS_CHAR.get(self.etat, "I"),
            "navette": {
                "x": round(self.x, 2),
                "y": round(self.y, 2),
                "vx": round(self.vx, 2),
                "vy": round(self.vy, 2),
                "roll": round(self.roll, 1),
                "thruster": bool(self.thruster and self.carburant > 0.0),
                "thruster_demande": bool(self.thruster),
                "carburant": round(self.carburant, 2),
                "carburant_pct": round(self.carburant_pct(), 1),
            },
            "cible_x": round(self.cible_x, 2),
            "dx": round(self.x - self.cible_x, 2),
            "parametres": self.parametres.to_dict(),
            "trajectoire": [list(pt) for pt in self.trajectoire],
            "ble_connecte": ble_connecte,
            "danger": self.calculer_danger(),
            "resultat": self.resultat,
            "score": self.score,
            "duree_s": round(self.duree_s, 2),
        }
