from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

RASPBERRY_PI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RASPBERRY_PI_DIR not in sys.path:
    sys.path.insert(0, RASPBERRY_PI_DIR)

import app as app_module
import ble_mission_service
from ble_mission_service import (
    BleakError,
    CMD_TX_UUID,
    DEVICE_NAME,
    SERVICE_UUID,
    TELEM_RX_UUID,
    boucle_client_ble,
    envoyer_telemetrie_ble,
    formater_telemetrie_ble,
    parser_commande_ble,
    traiter_notification_commande,
)
from physics import (
    CONSO_CARBURANT_PAR_SEC,
    ParametresMission,
    SimulateurMission,
    valider_parametres,
)


class TestPhysicsEngine(unittest.TestCase):


    def test_parametres_defauts_et_validation(self) -> None:
        p = ParametresMission()
        self.assertEqual(p.hauteur_max, 140.0)
        p_haut = ParametresMission(hauteur_depart=120.0)
        self.assertEqual(p_haut.hauteur_max, 160.0)

        valide = valider_parametres({"gravite": 1.6, "hauteur_depart": 100})
        self.assertAlmostEqual(valide.gravite, 1.6)
        self.assertEqual(valide.hauteur_max, 140.0)

        for mauvais in [
            {"gravite": 50.0},
            {"gravite": "abc"},
            {"carburant_initial": 0},
            {"v_descente_max": -5},
        ]:
            with self.assertRaises(ValueError):
                valider_parametres(mauvais)

    def test_lancement_initial_et_gravite(self) -> None:
        sim = SimulateurMission()
        sim.lancer()
        self.assertEqual(sim.etat, "en_cours")
        self.assertEqual(sim.x, 0.0)
        self.assertEqual(sim.y, 60.0)
        self.assertGreaterEqual(sim.cible_x, -30.0)
        self.assertLessEqual(sim.cible_x, 30.0)

        sim.avancer_pas(1.0, roll=0.0, thruster=False)
        self.assertAlmostEqual(sim.vy, -1.6)
        self.assertAlmostEqual(sim.y, 58.4)
        self.assertEqual(sim.carburant, 200.0)

    def test_propulsion_consommation_et_carburant_vide(self) -> None:
        p = ParametresMission(carburant_initial=7.0, hauteur_depart=80.0)
        sim = SimulateurMission(p)
        sim.lancer(cible_x=0.0)


        sim.avancer_pas(0.5, roll=0.0, thruster=True)
        self.assertAlmostEqual(sim.carburant, 0.0)
        vy_apres_poussee = sim.vy
        self.assertAlmostEqual(vy_apres_poussee, (9.0 - 1.6) * 0.5)


        sim.avancer_pas(0.5, roll=30.0, thruster=True)
        self.assertEqual(sim.carburant, 0.0)
        self.assertAlmostEqual(sim.vx, 0.0)
        self.assertAlmostEqual(sim.vy, vy_apres_poussee - 1.6 * 0.5)

    def test_inclinaison_clamp_et_freinage_sans_inversion(self) -> None:
        p = ParametresMission(taux_ralentissement_horiz=2.0, v_laterale_max=6.0)
        sim = SimulateurMission(p)
        sim.lancer(cible_x=0.0)


        sim.avancer_pas(1.0, roll=85.0, thruster=True)
        self.assertEqual(sim.roll, 60.0)
        ax_attendu = 9.0 * math.sin(math.radians(60.0))
        vx_attendu = min(6.0, max(0.0, ax_attendu * 1.0 - 2.0 * 1.0))
        self.assertAlmostEqual(sim.vx, vx_attendu, places=4)


        for _ in range(20):
            sim.avancer_pas(0.25, roll=0.0, thruster=False)
            self.assertGreaterEqual(sim.vx, 0.0)
        self.assertEqual(sim.vx, 0.0)


        sim.vx = -0.3
        sim.avancer_pas(1.0, roll=0.0, thruster=False)
        self.assertEqual(sim.vx, 0.0)

    def test_atterrissage_seuil_exact_reussi(self) -> None:
        p = ParametresMission(
            gravite=3.5,
            hauteur_depart=10.0,
            vitesse_seuil_atterrissage=3.5,
        )
        sim = SimulateurMission(p)
        sim.lancer(cible_x=12.5)
        sim.x = 10.0
        sim.y = 1.0
        sim.vy = 0.0


        sim.avancer_pas(1.0, roll=0.0, thruster=False)
        self.assertEqual(sim.etat, "reussi")
        self.assertEqual(sim.y, 0.0)
        self.assertAlmostEqual(sim.score, 2.5)
        self.assertEqual(sim.resultat, "Atterrissage reussi")

    def test_atterrissage_vitesse_excessive_echec(self) -> None:
        p = ParametresMission(gravite=5.0, hauteur_depart=10.0, vitesse_seuil_atterrissage=3.5)
        sim = SimulateurMission(p)
        sim.lancer(cible_x=0.0)
        sim.y = 1.0
        sim.vy = -4.0
        sim.avancer_pas(0.5, roll=0.0, thruster=False)

        self.assertEqual(sim.etat, "echec")
        self.assertIsNone(sim.score)
        self.assertEqual(sim.resultat, "Vitesse d'atterrissage excessive")

    def test_sortie_zone_horizontale_et_plafond(self) -> None:

        sim_x = SimulateurMission()
        sim_x.lancer(cible_x=0.0)
        sim_x.x = 49.5
        sim_x.vx = 4.0
        sim_x.avancer_pas(0.5, roll=0.0, thruster=False)
        self.assertEqual(sim_x.etat, "echec")
        self.assertEqual(sim_x.resultat, "Sortie de la zone d'operation")


        sim_y = SimulateurMission()
        sim_y.lancer(cible_x=0.0)
        sim_y.y = sim_y.parametres.hauteur_max - 0.5
        sim_y.vy = 5.0
        sim_y.avancer_pas(0.5, roll=0.0, thruster=True)
        self.assertEqual(sim_y.etat, "echec")
        self.assertEqual(sim_y.resultat, "Sortie de la zone d'operation")

    def test_abandon_et_niveaux_danger(self) -> None:
        sim = SimulateurMission()
        sim.lancer(cible_x=0.0)
        self.assertEqual(sim.calculer_danger(), 0)


        sim.y = 20.0
        sim.vy = -5.5
        self.assertEqual(sim.calculer_danger(), 1)


        sim.y = 60.0
        sim.vy = -1.0
        sim.carburant = 40.0
        self.assertEqual(sim.calculer_danger(), 2)


        sim.carburant = 160.0
        sim.x = -40.0
        self.assertEqual(sim.calculer_danger(), 3)


        self.assertTrue(sim.abandonner())
        self.assertEqual(sim.etat, "abandon")
        self.assertEqual(sim.resultat, "Abandonnee par l'operateur")
        self.assertFalse(sim.abandonner())


class TestFlaskAppAndPersistence(unittest.TestCase):


    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "missions_test.json")
        self.flask_app = app_module.create_app(
            db_path=self.db_path, start_sim_thread=False
        )
        self.flask_app.config["TESTING"] = True
        self.client = self.flask_app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_routes_page_principale_et_etat(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("mission-canvas", html)
        self.assertIn("Démarrer la mission", html)

        resp_etat = self.client.get("/api/etat")
        self.assertEqual(resp_etat.status_code, 200)
        data = resp_etat.get_json()
        for cle in (
            "etat",
            "navette",
            "cible_x",
            "parametres",
            "trajectoire",
            "ble_connecte",
            "danger",
            "resultat",
            "score",
        ):
            self.assertIn(cle, data)

    def test_demarrer_commande_abandonner_et_historique(self) -> None:

        self.assertEqual(self.client.post("/api/abandonner").status_code, 400)


        resp_bad = self.client.post("/api/demarrer", json={"gravite": 99.0})
        self.assertEqual(resp_bad.status_code, 400)


        resp_start = self.client.post(
            "/api/demarrer",
            json={"gravite": 2.0, "hauteur_depart": 90.0},
        )
        self.assertEqual(resp_start.status_code, 200)
        self.assertEqual(resp_start.get_json()["etat"], "en_cours")


        resp_cmd = self.client.post(
            "/api/commande", json={"roll": -25.0, "thruster": True}
        )
        self.assertEqual(resp_cmd.status_code, 200)
        self.assertEqual(resp_cmd.get_json()["roll"], -25.0)
        self.assertTrue(resp_cmd.get_json()["thruster"])

        self.assertEqual(
            self.client.post("/api/commande", json={"roll": "bad"}).status_code,
            400,
        )


        resp_abandon = self.client.post("/api/abandonner")
        self.assertEqual(resp_abandon.status_code, 200)
        self.assertEqual(resp_abandon.get_json()["etat"], "abandon")


        gest = self.flask_app.config["GESTIONNAIRE"]
        gest.demarrer_mission({"gravite": 15.0, "hauteur_depart": 10.0}, cible_x=0.0)
        for _ in range(40):
            gest.avancer_simulation(0.1)

        resp_hist = self.client.get("/api/historique")
        self.assertEqual(resp_hist.status_code, 200)
        missions = resp_hist.get_json()["missions"]
        self.assertEqual(len(missions), 2)
        self.assertEqual(missions[0]["etat"], "echec")
        self.assertEqual(missions[1]["etat"], "abandon")

        with open(self.db_path, "r", encoding="utf-8") as fichier:
            contenu = json.load(fichier)
        self.assertEqual(len(contenu["missions"]), 2)

    def test_thread_simulation_20hz_et_arret(self) -> None:
        live_app = app_module.create_app(
            db_path=self.db_path, start_sim_thread=True
        )
        try:
            gest = live_app.config["GESTIONNAIRE"]
            gest.demarrer_mission({"gravite": 5.0, "hauteur_depart": 80.0}, cible_x=0.0)
            time.sleep(0.18)
            etat = gest.obtenir_etat()
            self.assertGreater(etat["duree_s"], 0.0)
            self.assertLess(etat["navette"]["y"], 80.0)
        finally:
            live_app.config["SIM_STOP_EVENT"].set()
            live_app.config["SIM_THREAD"].join(timeout=1.0)


class TestBleMissionContract(unittest.TestCase):


    def test_constantes_gatt_exactes(self) -> None:
        self.assertEqual(DEVICE_NAME, "MissionSpatiale_ESP32")
        self.assertEqual(SERVICE_UUID, "a1b2c3d4-5e6f-4789-abcd-ef0123456700")
        self.assertEqual(CMD_TX_UUID, "a1b2c3d4-5e6f-4789-abcd-ef0123456701")
        self.assertEqual(TELEM_RX_UUID, "a1b2c3d4-5e6f-4789-abcd-ef0123456702")

    def test_parser_commande_ble(self) -> None:
        self.assertEqual(parser_commande_ble(b"-12.5,1"), (-12.5, True))
        self.assertEqual(parser_commande_ble(b"0.0,0\x00"), (0.0, False))
        self.assertEqual(parser_commande_ble("-95,1"), (-60.0, True))
        self.assertIsNone(parser_commande_ble(b"invalide"))
        self.assertIsNone(parser_commande_ble(b"12.0,2"))
        self.assertIsNone(parser_commande_ble(b"nan,1"))

    def test_formater_telemetrie_et_envoi_ble(self) -> None:
        snapshot = {
            "etat": "en_cours",
            "etat_char": "R",
            "navette": {
                "x": 15.0,
                "y": 42.34,
                "vy": -2.46,
                "vx": 1.24,
                "carburant_pct": 74.6,
            },
            "cible_x": 5.0,
            "dx": 10.0,
            "danger": 1,
        }
        trame = formater_telemetrie_ble(snapshot)
        self.assertEqual(trame, b"R,42.3,-2.5,1.2,75,10.0,1")


        for etat, attendu in [
            ("inactif", "I"),
            ("en_cours", "R"),
            ("reussi", "W"),
            ("echec", "L"),
            ("abandon", "A"),
        ]:
            trame_etat = formater_telemetrie_ble({"etat": etat, "navette": {}})
            self.assertTrue(trame_etat.decode("ascii").startswith(f"{attendu},"))


        temp_dir = tempfile.TemporaryDirectory()
        try:
            gest = app_module.GestionnaireMission(
                os.path.join(temp_dir.name, "m.json")
            )
            gest.demarrer_mission(cible_x=0.0)
            self.assertTrue(traiter_notification_commande(gest, b"18.5,1"))
            self.assertFalse(traiter_notification_commande(gest, b"corrompu"))

            mock_client = MagicMock()
            mock_client.services = None
            mock_client.write_gatt_char = AsyncMock()
            envoyee = asyncio.run(envoyer_telemetrie_ble(mock_client, gest))
            mock_client.write_gatt_char.assert_awaited_once_with(
                TELEM_RX_UUID, envoyee, response=False
            )
        finally:
            temp_dir.cleanup()

    def test_boucle_ble_gere_bleak_error_proprement(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        try:
            gest = app_module.GestionnaireMission(
                os.path.join(temp_dir.name, "m.json")
            )

            async def _executer() -> None:
                stop_event = asyncio.Event()

                async def _scan_echoue(*_args, **_kwargs):
                    stop_event.set()
                    raise BleakError("Adaptateur BLE absent")

                with patch.object(
                    ble_mission_service.BleakScanner,
                    "find_device_by_filter",
                    side_effect=_scan_echoue,
                ):
                    await boucle_client_ble(
                        gest, reconnect_delay=0.01, stop_event=stop_event
                    )

            asyncio.run(_executer())
            self.assertFalse(gest.obtenir_etat()["ble_connecte"])
        finally:
            temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
