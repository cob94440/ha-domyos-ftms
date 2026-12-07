# Domyos FTMS pour Home Assistant

Intégration custom Bluetooth Low Energy (FTMS `0x1826`) conçue pour les équipements **Domyos / Decathlon** récents (**EB900B**, **T900D**, **Rameur 500B**) — sans QZ ni pont MQTT.

## Fonctionnalités
- **Auto-découverte Bluetooth native** (via dongle USB HA ou ESP32 Bluetooth Proxy) avec détection automatique du type de machine (`Indoor Bike`, `Treadmill`, `Rower`).
- **Connexion / déconnexion 100 % automatique** dès l'allumage ou l'arrêt de la machine.
- **Télémétrie temps réel** : Vitesse, Cadence (`rpm` / `spm`), Puissance (`W`), Distance (`km`), Calories (`kcal`), Durée (`s`), Fréquence cardiaque (`bpm`), Résistance / Inclinaison (`%`), Signal BLE (`dBm`).
- **Pilotage FTMS Control Point (`0x2AD9`)** :
  - **T900D** : Vitesse cible, Inclinaison cible, Démarrer / Pause / Arrêter.
  - **EB900B** : Résistance cible, Puissance cible (ERG), Démarrer / Pause / Arrêter.
  - **500B** : Résistance cible, Démarrer / Pause / Arrêter.
- **Switch `Pause BLE`** : déconnecte immédiatement la machine et suspend la reconnexion automatique pour libérer le Bluetooth (ex. Kinomap / Zwift).

## Installation (quand tu seras prêt)
1. Copier le dossier `custom_components/domyos_ftms` dans `/config/custom_components/domyos_ftms`.
2. Redémarrer Home Assistant.
3. Allumer chaque machine (**EB900B** déjà repéré en `1C:7D:82:06:2A:75`, puis **T900D** et **500B**) : elles apparaîtront automatiquement dans **Paramètres → Appareils et services**.
