# Mission Spatiale — Simulateur IoT ESP32 & Raspberry Pi

Système embarqué et interface web temps réel simulant le pilotage et l'atterrissage d'une navette spatiale. Une manette matérielle basée sur **ESP32** lit l'inclinaison via un capteur inertiel **MPU6050** et communique en **Bluetooth Low Energy (BLE)** avec un serveur **Python / Flask** sur **Raspberry Pi**, qui calcule la physique de vol et renvoie la télémétrie en continu.

## Architecture

```text
[Manette ESP32 (C++ / Arduino)]  <-- BLE bidirectionnel -->  [Raspberry Pi (Python / Flask)]  <-->  [Interface Web temps réel]
  • MPU6050 (I2C, roulis filtré)                               • Moteur physique (physics.py)         • Tableau de bord & contrôle
  • Boutons Thruster & Tare                                    • Client BLE (bleak)                   • Télémétrie (altitude, vitesse,
  • LCD I2C + Bargraph LED + Buzzer                            • Tests unitaires (unittest)             carburant, état mission)
```

## Composantes matérielles (ESP32)

- **Capteur inertiel** : MPU6050 sur bus I2C (`SDA=21`, `SCL=22`, adresse `0x68`) avec filtre passe-bas pour le roulis (`±60°`)
- **Commandes physiques** : bouton propulseur (`PIN 27`) et bouton de tare/calibration (`PIN 26`) avec anti-rebond logiciel
- **Affichage & retour** : écran LCD I2C (`0x3F`), registre à décalage pour indicateur LED (`DATA=23`, `CLK=18`, `LATCH=5`), DELs d'état (verte `19`, rouge `16`) et buzzer (`15`)
- **Connectivité** : serveur BLE `MissionSpatiale_ESP32` (notifications commandes + réception télémétrie)

## Structure du dépôt

```text
├── esp32_commande_navette/
│   └── esp32_commande_navette.ino   # Firmware ESP32 (I2C, BLE, contrôle matériel)
└── raspberry_pi/
    ├── app.py                       # Serveur Flask + thread simulation & BLE
    ├── physics.py                   # Moteur physique (gravité, poussée, carburant, atterrissage)
    ├── ble_mission_service.py       # Client BLE asynchrone (bleak)
    ├── requirements.txt             # Dépendances Python (Flask, bleak)
    ├── static/                      # Frontend JS & CSS
    ├── templates/index.html         # Interface de pilotage & télémétrie
    └── tests/test_mission.py        # Tests unitaires (physique + protocole BLE)
```

## Installation & Exécution (Raspberry Pi / Local)

```bash
cd raspberry_pi
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Lancer le serveur web (mode simulation seule)
python3 app.py --host 0.0.0.0 --port 5000

# Lancer avec la connexion BLE vers l'ESP32
python3 app.py --host 0.0.0.0 --port 5000 --with-ble
```

## Tests unitaires

```bash
cd raspberry_pi
python3 -m unittest discover -s tests -v
```

## Technologies utilisées

- **Embarqué** : C++, Arduino / ESP32, BLE (GATT), I2C, MPU6050
- **Backend & Temps réel** : Python 3, Flask, `bleak`, multithreading (`threading`, `asyncio`)
- **Frontend & Qualité** : HTML5, CSS3, JavaScript, `unittest`
