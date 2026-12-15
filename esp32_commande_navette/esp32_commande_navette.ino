#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>
#include <mutex>
#include <cmath>
#include <cstring>
#include <cstdio>


constexpr int PIN_I2C_SDA        = 21;
constexpr int PIN_I2C_SCL        = 22;
constexpr uint32_t I2C_CLOCK_HZ  = 50000;
constexpr uint8_t ADDR_MPU6050   = 0x68;
constexpr uint8_t ADDR_LCD       = 0x3F;

constexpr uint8_t MPU_REG_PWR_MGMT_1   = 0x6B;
constexpr uint8_t MPU_REG_ACCEL_XOUT_H = 0x3B;
constexpr float ALPHA_FILTRE_ROLL      = 0.25f;
constexpr float ROLL_LIMITE_DEG        = 60.0f;


constexpr int PIN_SR_DATA  = 23;
constexpr int PIN_SR_CLK   = 18;
constexpr int PIN_SR_LATCH = 5;


constexpr int PIN_THRUSTER = 27;
constexpr int PIN_TARE     = 26;
constexpr unsigned long ANTIREBOND_THRUSTER_MS = 20;
constexpr unsigned long ANTIREBOND_TARE_MS     = 30;


constexpr int PIN_BUZZER    = 15;
constexpr int PIN_LED_VERTE = 19;
constexpr int PIN_LED_ROUGE = 16;


constexpr const char* DEVICE_NAME   = "MissionSpatiale_ESP32";
constexpr const char* SERVICE_UUID  = "a1b2c3d4-5e6f-4789-abcd-ef0123456700";
constexpr const char* CMD_TX_UUID   = "a1b2c3d4-5e6f-4789-abcd-ef0123456701";
constexpr const char* TELEM_RX_UUID = "a1b2c3d4-5e6f-4789-abcd-ef0123456702";
constexpr unsigned long PERIODE_NOTIFY_BLE_MS = 66;


std::mutex mutexEtat;
std::mutex mutexI2C;


bool bleConnecte       = false;
float rollCommande     = 0.0f;
bool thrusterActif     = false;


char etatMission       = 'I';
float telemAlt         = 0.0f;
float telemVy          = 0.0f;
float telemVx          = 0.0f;
float telemFuelPct     = 100.0f;
float telemDx          = 0.0f;
int telemDanger        = 0;


LiquidCrystal_I2C lcd(ADDR_LCD, 16, 2);
BLEServer* pServeurBle          = nullptr;
BLECharacteristic* pCharCmdTx   = nullptr;
BLECharacteristic* pCharTelemRx = nullptr;

char dernierLcdL0[17]   = "";
char dernierLcdL1[17]   = "";
uint8_t dernierMotif7Seg = 0x00;
bool septSegInitialise   = false;


constexpr uint8_t SEG_DP = 0b10000000;

const uint8_t SEG_CHIFFRES[10] = {
    0b00111111,
    0b00000110,
    0b01011011,
    0b01001111,
    0b01100110,
    0b01101101,
    0b01111101,
    0b00000111,
    0b01111111,
    0b01101111
};

constexpr uint8_t SEG_LETTRE_P = 0b01110011;
constexpr uint8_t SEG_LETTRE_O = 0b01011100;
constexpr uint8_t SEG_LETTRE_E = 0b01111001;
constexpr uint8_t SEG_LETTRE_A = 0b01110111;


class CallbacksServeurBle : public BLEServerCallbacks {
    void onConnect(BLEServer* pServer) override {
        {
            std::lock_guard<std::mutex> verrou(mutexEtat);
            bleConnecte = true;
        }
        Serial.println("[BLE] Raspberry Pi connecte.");
    }

    void onDisconnect(BLEServer* pServer) override {
        {
            std::lock_guard<std::mutex> verrou(mutexEtat);
            bleConnecte = false;
            etatMission = 'I';
            telemDanger = 0;
        }
        Serial.println("[BLE] Deconnecte -> redemarrage publicite BLE.");
        pServer->startAdvertising();
    }
};

class CallbacksTelemRx : public BLECharacteristicCallbacks {
    void onWrite(BLECharacteristic* pCharacteristic) override {

        auto valeur = pCharacteristic->getValue();
        size_t len = valeur.length();
        if (len == 0) {
            return;
        }

        char buf[64];
        size_t copie = (len < sizeof(buf) - 1) ? len : (sizeof(buf) - 1);
        memcpy(buf, valeur.c_str(), copie);
        buf[copie] = '\0';

        char etatLu = 'I';
        float alt = 0.0f, vy = 0.0f, vx = 0.0f, fuel = 0.0f, dx = 0.0f;
        int danger = 0;

        if (sscanf(buf, " %c,%f,%f,%f,%f,%f,%d",
                   &etatLu, &alt, &vy, &vx, &fuel, &dx, &danger) == 7) {
            if (etatLu == 'I' || etatLu == 'R' || etatLu == 'W' ||
                etatLu == 'L' || etatLu == 'A') {
                std::lock_guard<std::mutex> verrou(mutexEtat);
                etatMission  = etatLu;
                telemAlt     = alt;
                telemVy      = vy;
                telemVx      = vx;
                telemFuelPct = fuel;
                telemDx      = dx;
                telemDanger  = danger;
            }
        }
    }
};


bool lireMpu6050RollBrut(float& rollDeg) {
    std::lock_guard<std::mutex> verrou(mutexI2C);
    Wire.beginTransmission(ADDR_MPU6050);
    Wire.write(MPU_REG_ACCEL_XOUT_H);
    if (Wire.endTransmission(false) != 0) {
        return false;
    }

    uint8_t recus = Wire.requestFrom(ADDR_MPU6050, static_cast<uint8_t>(6), static_cast<uint8_t>(true));
    if (recus < 6 || Wire.available() < 6) {
        return false;
    }

    int16_t rawX = static_cast<int16_t>((static_cast<uint16_t>(Wire.read()) << 8) | Wire.read());
    int16_t rawY = static_cast<int16_t>((static_cast<uint16_t>(Wire.read()) << 8) | Wire.read());
    int16_t rawZ = static_cast<int16_t>((static_cast<uint16_t>(Wire.read()) << 8) | Wire.read());
    (void)rawX;

    float accY = rawY / 16384.0f;
    float accZ = rawZ / 16384.0f;
    rollDeg = atan2f(accY, accZ) * 180.0f / PI;
    return true;
}

void formaterLigne16(char* dest, const char* texte) {
    int len = static_cast<int>(strlen(texte));
    for (int i = 0; i < 16; ++i) {
        dest[i] = (i < len) ? texte[i] : ' ';
    }
    dest[16] = '\0';
}

void afficherLcdSiModifie(const char* texteL0, const char* texteL1) {
    char l0[17];
    char l1[17];
    formaterLigne16(l0, texteL0);
    formaterLigne16(l1, texteL1);

    std::lock_guard<std::mutex> verrou(mutexI2C);
    if (strcmp(l0, dernierLcdL0) == 0 && strcmp(l1, dernierLcdL1) == 0) {
        return;
    }

    lcd.setCursor(0, 0);
    lcd.print(l0);
    lcd.setCursor(0, 1);
    lcd.print(l1);

    snprintf(dernierLcdL0, sizeof(dernierLcdL0), "%s", l0);
    snprintf(dernierLcdL1, sizeof(dernierLcdL1), "%s", l1);
}


void initialiser74HC595() {
    pinMode(PIN_SR_DATA, OUTPUT);
    pinMode(PIN_SR_CLK, OUTPUT);
    pinMode(PIN_SR_LATCH, OUTPUT);
    digitalWrite(PIN_SR_DATA, LOW);
    digitalWrite(PIN_SR_CLK, LOW);
    digitalWrite(PIN_SR_LATCH, LOW);
}

void afficher7SegmentsSiModifie(uint8_t motif) {
    if (septSegInitialise && motif == dernierMotif7Seg) {
        return;
    }

    digitalWrite(PIN_SR_LATCH, LOW);
    shiftOut(PIN_SR_DATA, PIN_SR_CLK, MSBFIRST, static_cast<uint8_t>(~motif));
    digitalWrite(PIN_SR_LATCH, HIGH);

    dernierMotif7Seg = motif;
    septSegInitialise = true;
}


void tacheCapteursEtBle(void* parametre) {
    (void)parametre;

    float rollOffsetDeg = 0.0f;
    float rollFiltreDeg = 0.0f;
    bool filtreInitialise = false;

    bool thrusterBrutPrec = HIGH;
    bool thrusterStable   = HIGH;
    unsigned long chgThrusterMs = 0;

    bool tareBrutPrec = HIGH;
    bool tareStable   = HIGH;
    unsigned long chgTareMs = 0;

    unsigned long dernierEnvoiBleMs = 0;

    for (;;) {
        unsigned long maintenant = millis();


        float rollBrut = 0.0f;
        bool mpuOk = lireMpu6050RollBrut(rollBrut);


        bool lecTare = digitalRead(PIN_TARE);
        if (lecTare != tareBrutPrec) {
            tareBrutPrec = lecTare;
            chgTareMs = maintenant;
        }
        if ((maintenant - chgTareMs) >= ANTIREBOND_TARE_MS && lecTare != tareStable) {
            tareStable = lecTare;
            if (tareStable == LOW && mpuOk) {
                rollOffsetDeg = rollBrut;
                rollFiltreDeg = 0.0f;
                filtreInitialise = true;
                Serial.printf("[TARE] Zero calibre (offset=%.2f deg)\n", rollOffsetDeg);
            }
        }

        if (mpuOk) {
            float rollNet = rollBrut - rollOffsetDeg;
            if (rollNet > 180.0f) rollNet -= 360.0f;
            if (rollNet < -180.0f) rollNet += 360.0f;

            if (!filtreInitialise) {
                rollFiltreDeg = rollNet;
                filtreInitialise = true;
            } else {
                rollFiltreDeg = ALPHA_FILTRE_ROLL * rollNet + (1.0f - ALPHA_FILTRE_ROLL) * rollFiltreDeg;
            }
        }

        float rollBorne = constrain(rollFiltreDeg, -ROLL_LIMITE_DEG, ROLL_LIMITE_DEG);
        if (fabsf(rollBorne) < 0.05f) {
            rollBorne = 0.0f;
        }


        bool lecThr = digitalRead(PIN_THRUSTER);
        if (lecThr != thrusterBrutPrec) {
            thrusterBrutPrec = lecThr;
            chgThrusterMs = maintenant;
        }
        if ((maintenant - chgThrusterMs) >= ANTIREBOND_THRUSTER_MS) {
            thrusterStable = lecThr;
        }
        bool thrActif = (thrusterStable == LOW);

        bool estConnecte = false;
        {
            std::lock_guard<std::mutex> verrou(mutexEtat);
            rollCommande  = rollBorne;
            thrusterActif = thrActif;
            estConnecte   = bleConnecte;
        }


        if (estConnecte && (maintenant - dernierEnvoiBleMs) >= PERIODE_NOTIFY_BLE_MS) {
            dernierEnvoiBleMs = maintenant;
            char trame[24];
            snprintf(trame, sizeof(trame), "%.1f,%d", rollBorne, thrActif ? 1 : 0);
            pCharCmdTx->setValue(reinterpret_cast<uint8_t*>(trame), strlen(trame));
            pCharCmdTx->notify();
        }

        vTaskDelay(pdMS_TO_TICKS(20));
    }
}


void mettreAJourBuzzer(char etat, int danger, bool nouvelleFin, unsigned long maintenant) {
    static unsigned long finSonFinMs    = 0;
    static unsigned long debutDoubleMs  = 0;
    static bool doubleBipEnCours        = false;
    static int freqActive               = 0;

    auto couperBuzzer = [&]() {
        if (freqActive != 0) {
            noTone(PIN_BUZZER);
            freqActive = 0;
        }

        digitalWrite(PIN_BUZZER, LOW);
    };

    auto jouerFreq = [&](int freq) {
        if (freqActive != freq) {
            tone(PIN_BUZZER, freq);
            freqActive = freq;
        }
    };

    if (etat == 'R' || etat == 'I') {
        doubleBipEnCours = false;
        finSonFinMs = 0;
    }

    if (nouvelleFin) {
        doubleBipEnCours = false;
        if (etat == 'W') {
            doubleBipEnCours = true;
            debutDoubleMs = maintenant;
            jouerFreq(3800);
            return;
        } else if (etat == 'L') {
            finSonFinMs = maintenant + 450;
            jouerFreq(3200);
            return;
        } else if (etat == 'A') {
            finSonFinMs = maintenant + 180;
            jouerFreq(3600);
            return;
        }
    }

    if (doubleBipEnCours) {
        unsigned long ecoule = maintenant - debutDoubleMs;
        if (ecoule < 130) {
            jouerFreq(3800);
        } else if (ecoule < 190) {
            couperBuzzer();
        } else if (ecoule < 420) {
            jouerFreq(4200);
        } else {
            doubleBipEnCours = false;
            couperBuzzer();
        }
        return;
    }

    if (finSonFinMs != 0) {
        if (maintenant < finSonFinMs) {
            return;
        }
        finSonFinMs = 0;
        couperBuzzer();
    }

    if (etat == 'R') {
        if (danger == 1 || danger == 3) {

            if (((maintenant / 120) % 2) == 0) {
                jouerFreq(4000);
            } else {
                couperBuzzer();
            }
            return;
        }
        if (danger == 2) {

            if ((maintenant % 800) < 160) {
                jouerFreq(3600);
            } else {
                couperBuzzer();
            }
            return;
        }
    }

    couperBuzzer();
}

void tacheAffichageEtAlertes(void* parametre) {
    (void)parametre;

    char etatPrecedent = 'I';

    for (;;) {
        char etatSnap;
        float altSnap, vySnap, fuelSnap, dxSnap, rollSnap;
        int dangerSnap;
        bool bleSnap;

        {
            std::lock_guard<std::mutex> verrou(mutexEtat);
            etatSnap   = etatMission;
            altSnap    = telemAlt;
            vySnap     = telemVy;
            fuelSnap   = telemFuelPct;
            dxSnap     = telemDx;
            dangerSnap = telemDanger;
            bleSnap    = bleConnecte;
            rollSnap   = rollCommande;
        }

        unsigned long maintenant = millis();
        bool chgEtat = (etatSnap != etatPrecedent);
        bool nouvelleFin = chgEtat &&
                           (etatSnap == 'W' || etatSnap == 'L' || etatSnap == 'A');
        etatPrecedent = etatSnap;


        static unsigned long dernierLcdMs = 0;
        if (chgEtat) {
            std::lock_guard<std::mutex> verrou(mutexI2C);
            lcd.init();
            lcd.backlight();
            Wire.setClock(I2C_CLOCK_HZ);
            dernierLcdL0[0] = '\0';
            dernierLcdL1[0] = '\0';
        }
        if (chgEtat || (maintenant - dernierLcdMs) >= 250) {
            dernierLcdMs = maintenant;
            char l0[17] = "";
            char l1[17] = "";

            if (etatSnap == 'R') {
                int iAlt  = static_cast<int>(lroundf(altSnap));
                int iVy   = static_cast<int>(lroundf(vySnap));
                int iFuel = constrain(static_cast<int>(lroundf(fuelSnap)), 0, 100);
                int iDx   = static_cast<int>(lroundf(dxSnap));
                int iRoll = static_cast<int>(lroundf(rollSnap));
                const char* al = "OK";
                if (dangerSnap == 1) {
                    al = "!V";
                } else if (dangerSnap == 2) {
                    al = "!F";
                } else if (dangerSnap == 3) {
                    al = "!B";
                }

                if (snprintf(l0, sizeof(l0), "A:%dm Vy:%d F:%d%%", iAlt, iVy, iFuel) > 16) {
                    if (snprintf(l0, sizeof(l0), "A:%d Vy:%d F:%d%%", iAlt, iVy, iFuel) > 16) {
                        snprintf(l0, sizeof(l0), "A%d Vy%d F%d%%", iAlt, iVy, iFuel);
                    }
                }

                char dirBuf[8];
                if (iDx > 1) {
                    snprintf(dirBuf, sizeof(dirBuf), "<G%dm", iDx);
                } else if (iDx < -1) {
                    snprintf(dirBuf, sizeof(dirBuf), "D%dm>", -iDx);
                } else {
                    snprintf(dirBuf, sizeof(dirBuf), "=CIBLE");
                }
                if (snprintf(l1, sizeof(l1), "%s R:%+d %s", dirBuf, iRoll, al) > 16) {
                    snprintf(l1, sizeof(l1), "%s R%+d %s", dirBuf, iRoll, al);
                }
            } else if (etatSnap == 'W') {
                snprintf(l0, sizeof(l0), "ATTERRISSAGE OK!");
                if (snprintf(l1, sizeof(l1), "Dx:%+.1fm Vy:%+.1f", dxSnap, vySnap) > 16) {
                    snprintf(l1, sizeof(l1), "Dx:%+dm Vy:%+.1f", static_cast<int>(lroundf(dxSnap)), vySnap);
                }
            } else if (etatSnap == 'L') {
                snprintf(l0, sizeof(l0), "ECHEC MISSION!");
                snprintf(l1, sizeof(l1), "A:%dm Vy:%+.1f", static_cast<int>(lroundf(altSnap)), vySnap);
            } else if (etatSnap == 'A') {
                snprintf(l0, sizeof(l0), "MISSION ABANDON");
                snprintf(l1, sizeof(l1), "Arret operateur");
            } else {
                snprintf(l0, sizeof(l0), "Mission Spatiale");
                snprintf(l1, sizeof(l1), "%s", bleSnap ? "Pret (BLE OK)" : "Pret (BLE ..)");
            }
            afficherLcdSiModifie(l0, l1);
        }


        uint8_t motif7Seg = SEG_LETTRE_P;
        if (etatSnap == 'R') {
            int iFuel = constrain(static_cast<int>(lroundf(fuelSnap)), 0, 100);
            int dizaine = 0;
            if (fuelSnap > 0.0f && iFuel == 0) {
                dizaine = 1;
            } else if (iFuel == 0) {
                dizaine = 0;
            } else if (iFuel < 10) {
                dizaine = 1;
            } else {
                dizaine = constrain(iFuel / 10, 1, 9);
            }
            bool dpClignote = (dangerSnap != 0) && (((maintenant / 250) % 2) == 0);
            motif7Seg = SEG_CHIFFRES[dizaine] | (dpClignote ? SEG_DP : 0x00);
        } else if (etatSnap == 'W') {
            motif7Seg = SEG_LETTRE_O | SEG_DP;
        } else if (etatSnap == 'L') {
            motif7Seg = SEG_LETTRE_E;
        } else if (etatSnap == 'A') {
            motif7Seg = SEG_LETTRE_A;
        } else {
            motif7Seg = SEG_LETTRE_P;
        }
        afficher7SegmentsSiModifie(motif7Seg);


        bool ledVerte = ((etatSnap == 'R' && dangerSnap == 0) || etatSnap == 'W');
        bool ledRouge = ((etatSnap == 'R' && dangerSnap != 0) || etatSnap == 'L');
        digitalWrite(PIN_LED_VERTE, ledVerte ? HIGH : LOW);
        digitalWrite(PIN_LED_ROUGE, ledRouge ? HIGH : LOW);


        mettreAJourBuzzer(etatSnap, dangerSnap, nouvelleFin, maintenant);

        vTaskDelay(pdMS_TO_TICKS(50));
    }
}


void initialiserBle() {
    BLEDevice::init(DEVICE_NAME);

    pServeurBle = BLEDevice::createServer();
    pServeurBle->setCallbacks(new CallbacksServeurBle());

    BLEService* pService = pServeurBle->createService(SERVICE_UUID);

    pCharCmdTx = pService->createCharacteristic(
        CMD_TX_UUID,
        BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_NOTIFY
    );
    pCharCmdTx->addDescriptor(new BLE2902());
    uint8_t initCmd[] = "0.0,0";
    pCharCmdTx->setValue(initCmd, sizeof(initCmd) - 1);

    pCharTelemRx = pService->createCharacteristic(
        TELEM_RX_UUID,
        BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR
    );
    pCharTelemRx->setCallbacks(new CallbacksTelemRx());
    uint8_t initTelem[] = "I,80.0,0.0,0.0,100.0,0.0,0";
    pCharTelemRx->setValue(initTelem, sizeof(initTelem) - 1);

    pService->start();

    BLEAdvertising* pAdv = BLEDevice::getAdvertising();
    pAdv->addServiceUUID(SERVICE_UUID);
    pAdv->setScanResponse(true);
    pAdv->setMinPreferred(0x06);
    pAdv->setMinPreferred(0x12);
    BLEDevice::startAdvertising();

    Serial.printf("[BLE] Serveur '%s' actif.\n", DEVICE_NAME);
}

void setup() {

    pinMode(PIN_BUZZER, OUTPUT);
    digitalWrite(PIN_BUZZER, LOW);
    pinMode(PIN_LED_VERTE, OUTPUT);
    pinMode(PIN_LED_ROUGE, OUTPUT);
    digitalWrite(PIN_LED_VERTE, LOW);
    digitalWrite(PIN_LED_ROUGE, LOW);


    pinMode(PIN_THRUSTER, INPUT_PULLUP);
    pinMode(PIN_TARE, INPUT_PULLUP);

    Serial.begin(115200);
    Serial.println("\n=== Mission Spatiale ESP32 - Demarrage ===");


    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
    Wire.setClock(I2C_CLOCK_HZ);

    Wire.beginTransmission(ADDR_MPU6050);
    Wire.write(MPU_REG_PWR_MGMT_1);
    Wire.write(0x00);
    uint8_t mpuErr = Wire.endTransmission(true);
    Serial.printf("[I2C] MPU6050 (0x68) -> %s\n", (mpuErr == 0) ? "OK" : "NON DETECTE");

    delay(250);
    Wire.beginTransmission(ADDR_LCD);
    uint8_t lcdErr = Wire.endTransmission(true);
    Serial.printf("[I2C] LCD (0x%02X) -> %s\n", ADDR_LCD, (lcdErr == 0) ? "OK" : "NON DETECTE");

    lcd.init();
    lcd.backlight();
    lcd.clear();
    delay(50);
    afficherLcdSiModifie("Mission Spatiale", "Initialisation..");

    initialiser74HC595();
    afficher7SegmentsSiModifie(SEG_LETTRE_P);

    initialiserBle();


    xTaskCreatePinnedToCore(tacheCapteursEtBle, "tacheCapteursEtBle", 8192, nullptr, 2, nullptr, 1);
    xTaskCreatePinnedToCore(tacheAffichageEtAlertes, "tacheAffichageEtAlertes", 6144, nullptr, 1, nullptr, 1);

    Serial.println("[FREERTOS] Taches demarrees.");
}

void loop() {
    vTaskDelay(pdMS_TO_TICKS(1000));
}
