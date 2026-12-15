\
\
\
\
\
\
\
\


from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

try:
    from bleak import BleakClient, BleakScanner
    from bleak.exc import BleakError
except ImportError:
    BleakClient = None
    BleakScanner = None

    class BleakError(Exception):
        pass


from physics import ETATS_CHAR, ROLL_MAX_DEG, ROLL_MIN_DEG

DEVICE_NAME = "MissionSpatiale_ESP32"
SERVICE_UUID = "a1b2c3d4-5e6f-4789-abcd-ef0123456700"
CMD_TX_UUID = "a1b2c3d4-5e6f-4789-abcd-ef0123456701"
TELEM_RX_UUID = "a1b2c3d4-5e6f-4789-abcd-ef0123456702"

FREQUENCE_TELEMETRIE_HZ = 10.0

logger = logging.getLogger(__name__)


def parser_commande_ble(payload: bytes | bytearray | str) -> tuple[float, bool] | None:
\
\
\

    if isinstance(payload, (bytes, bytearray)):
        texte = payload.decode("utf-8", errors="replace")
    elif isinstance(payload, str):
        texte = payload
    else:
        return None

    texte = texte.replace("\x00", "").strip()
    if "," not in texte:
        return None

    parties = texte.split(",")
    if len(parties) != 2:
        return None

    roll_str, thruster_str = parties[0].strip(), parties[1].strip().lower()
    try:
        roll = float(roll_str)
    except ValueError:
        return None

    if not math.isfinite(roll):
        return None

    if thruster_str in {"1", "true", "on"}:
        thruster = True
    elif thruster_str in {"0", "false", "off"}:
        thruster = False
    else:
        return None

    roll_clamped = max(ROLL_MIN_DEG, min(ROLL_MAX_DEG, roll))
    return roll_clamped, thruster


def formater_telemetrie_ble(etat_snapshot: dict[str, Any]) -> bytes:
\
\
\
\
\

    etat = str(etat_snapshot.get("etat", "inactif"))
    etat_char = etat_snapshot.get("etat_char") or ETATS_CHAR.get(etat, "I")
    if etat_char not in {"I", "R", "W", "L", "A"}:
        etat_char = "I"

    navette = etat_snapshot.get("navette", {})
    alt = float(navette.get("y", 0.0))
    vy = float(navette.get("vy", 0.0))
    vx = float(navette.get("vx", 0.0))
    fuel_pct = int(round(float(navette.get("carburant_pct", 0.0))))
    fuel_pct = max(0, min(100, fuel_pct))

    if "dx" in etat_snapshot:
        dx = float(etat_snapshot["dx"])
    else:
        dx = float(navette.get("x", 0.0)) - float(etat_snapshot.get("cible_x", 0.0))

    danger = int(etat_snapshot.get("danger", 0))
    trame = f"{etat_char},{alt:.1f},{vy:.1f},{vx:.1f},{fuel_pct},{dx:.1f},{danger}"
    return trame.encode("ascii")


def _utiliser_write_avec_reponse(client: Any) -> bool:

    try:
        services = getattr(client, "services", None)
        if services is not None:
            carac = services.get_characteristic(TELEM_RX_UUID)
            props = getattr(carac, "properties", None) or []
            if "write-without-response" in props:
                return False
    except Exception:
        pass
    return False


async def envoyer_telemetrie_ble(client: Any, gestionnaire: Any) -> bytes:

    snapshot = gestionnaire.obtenir_etat()
    trame = formater_telemetrie_ble(snapshot)
    avec_reponse = _utiliser_write_avec_reponse(client)
    await client.write_gatt_char(TELEM_RX_UUID, trame, response=avec_reponse)
    return trame


def traiter_notification_commande(gestionnaire: Any, data: bytes | bytearray) -> bool:

    commande = parser_commande_ble(data)
    if commande is None:
        logger.warning("Trame BLE commande invalide : %r", bytes(data))
        return False
    roll, thruster = commande
    gestionnaire.appliquer_commande(roll, thruster)
    return True


async def _attendre_arret(
    delai: float, stop_event: asyncio.Event | None = None
) -> bool:

    if stop_event is None:
        await asyncio.sleep(delai)
        return False
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delai)
        return True
    except asyncio.TimeoutError:
        return False


async def _trouver_appareil_esp32(scan_timeout: float = 5.0) -> Any:

    if BleakScanner is None:
        raise RuntimeError(
            "La bibliothèque 'bleak' est requise pour démarrer le service BLE."
        )

    def _correspond(device: Any, adv_data: Any) -> bool:
        if getattr(device, "name", None) == DEVICE_NAME:
            return True
        uuids = getattr(adv_data, "service_uuids", None) or []
        return SERVICE_UUID.lower() in [u.lower() for u in uuids]

    return await BleakScanner.find_device_by_filter(
        _correspond, timeout=scan_timeout
    )


async def boucle_client_ble(
    gestionnaire: Any,
    scan_timeout: float = 5.0,
    reconnect_delay: float = 3.0,
    frequence_telem_hz: float = FREQUENCE_TELEMETRIE_HZ,
    stop_event: asyncio.Event | None = None,
) -> None:

    if BleakScanner is None or BleakClient is None:
        raise RuntimeError(
            "La bibliothèque 'bleak' est requise pour exécuter le client BLE."
        )

    intervalle_telem = 1.0 / max(1.0, float(frequence_telem_hz))
    logger.info("Démarrage du service BLE Mission Spatiale (cible : %s)...", DEVICE_NAME)

    while stop_event is None or not stop_event.is_set():
        gestionnaire.definir_ble_connecte(False)
        try:
            appareil = await _trouver_appareil_esp32(scan_timeout=scan_timeout)
            if appareil is None:
                logger.debug(
                    "Appareil %s introuvable, nouvel essai dans %.1fs...",
                    DEVICE_NAME,
                    reconnect_delay,
                )
                if await _attendre_arret(reconnect_delay, stop_event):
                    break
                continue

            loop = asyncio.get_running_loop()
            deconnecte_event = asyncio.Event()

            def _on_disconnect(_client: Any) -> None:
                logger.warning("Déconnexion BLE détectée (%s).", DEVICE_NAME)
                gestionnaire.definir_ble_connecte(False)
                loop.call_soon_threadsafe(deconnecte_event.set)

            def _on_notify(_sender: Any, data: bytearray) -> None:
                traiter_notification_commande(gestionnaire, bytes(data))

            logger.info(
                "Connexion à %s (%s)...",
                getattr(appareil, "name", DEVICE_NAME),
                getattr(appareil, "address", "adresse inconnue"),
            )

            async with BleakClient(
                appareil, disconnected_callback=_on_disconnect
            ) as client:
                gestionnaire.definir_ble_connecte(True)
                await client.start_notify(CMD_TX_UUID, _on_notify)
                deconnecte_event.clear()
                logger.info("Abonné aux commandes BLE (%s).", CMD_TX_UUID)

                while (
                    client.is_connected
                    and not deconnecte_event.is_set()
                    and (stop_event is None or not stop_event.is_set())
                ):
                    try:
                        await envoyer_telemetrie_ble(client, gestionnaire)
                    except BleakError as exc:
                        logger.error("Erreur d'écriture télémétrie BLE : %s", exc)
                        break

                    if await _attendre_arret(intervalle_telem, stop_event):
                        break

                if client.is_connected:
                    try:
                        await client.stop_notify(CMD_TX_UUID)
                    except BleakError:
                        pass

        except BleakError as exc:
            logger.error("Erreur BLE : %s. Reconnexion dans %.1fs...", exc, reconnect_delay)
        except OSError as exc:
            logger.error(
                "Adaptateur Bluetooth indisponible (%s). Nouvelle tentative dans %.1fs...",
                exc,
                reconnect_delay,
            )
        except asyncio.CancelledError:
            logger.info("Service BLE arrêté.")
            raise
        except Exception as exc:
            logger.exception("Erreur inattendue dans la boucle BLE : %s", exc)
        finally:
            gestionnaire.definir_ble_connecte(False)

        if await _attendre_arret(reconnect_delay, stop_event):
            break


def demarrer_service_ble_sync(
    gestionnaire: Any,
    scan_timeout: float = 5.0,
    reconnect_delay: float = 3.0,
) -> None:

    asyncio.run(
        boucle_client_ble(
            gestionnaire=gestionnaire,
            scan_timeout=scan_timeout,
            reconnect_delay=reconnect_delay,
        )
    )
