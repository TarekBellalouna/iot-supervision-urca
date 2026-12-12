# Plateforme de Supervision IoT Multi-Réseaux (LoRaWAN, Zigbee, Thread)

**Master 2 Développement d'Applications et Sécurité (DAS) — Université de Reims Champagne-Ardenne (URCA)**  
**Module :** RT0908 — Réseaux et protocoles de l'Internet des objets

---

## 1. Présentation du projet

Cette plateforme supervise en temps réel une flotte de **10 capteurs IoT simulés** répartis sur trois technologies radio aux contraintes distinctes, sans aucun matériel physique ni dépendance cloud externe :

* **LoRaWAN (3 nœuds Classe A + 2 passerelles) :** Émission de véritables trames physiques chiffrées (AES-128 `AppSKey` + signature CMAC `MIC` via `NwkSKey`), relais UDP Semtech vers **ChirpStack Gateway Bridge**, dédoublonnage multi-passerelles et décodage binaire par codec JavaScript dans **ChirpStack v4**.
* **Zigbee (1 Coordinateur + 2 Routeurs + 1 End Device sur pile) :** Simulation du modèle applicatif **ZCL** (*Zigbee Cluster Library*, Endpoint 1, clusters `0x0001`, `0x0402`, `0x0403`, `0x0405`), adressage IEEE 64 bits / NWK 16 bits, gestion du cycle de veille sur l'objet terminal et pont MQTT (`zigbee2mqtt/...`).
* **Thread / CoAP sur IPv6 (1 Leader, 1 Routeur, 1 FED, 1 SED) :** Maillage IPv6 ULA (`fd00:db8:1::/64`) où chaque nœud expose un serveur **CoAP** (`aiocoap` sur UDP `5683`, ressource `GET /sensor`) sur son adresse IPv6 stable (`ML-EID`).

---

## 2. Architecture globale

```text
[ LoRaWAN Sim (3 nœuds, 2 GW) ] ---> UDP 1700 ---> [ Gateway Bridge ] ---> [ ChirpStack v4 ]
                                                                                  |
[ Zigbee Sim (Coord + 3 nœuds) ] -------------------------------------------------+--> [ Broker Mosquitto 2.x ]
                                                                                  |      (Auth + ACL + Persistance)
[ Thread Sim (4 nœuds IPv6) ] ---> CoAP/IPv6 (fd00:db8:1::/64) -------------------+              |
       |                                                                          v              v
       +-------------------- Interrogation directe CoAP GET <------------- [ Core Backend (FastAPI) ]
                                                                           • Normalisation JSON
                                                                           • Validation plages & Dédoublonnage
                                                                           • API d'interrogation unifiée
                                                                           • Flux temps réel SSE
                                                                                  |
                                                                      +-----------+-----------+
                                                                      v                       v
                                                            [ PostgreSQL 16 ]       [ Dashboard React/TS ]
```

### Services Docker Compose

| Conteneur | Rôle principal | Port exposé |
| :--- | :--- | :---: |
| `postgres` | Persistance des bases `chirpstack` et `iot_platform` | Interne (`5432`) |
| `redis` | Sessions LoRaWAN, files d'attente et dédoublonnage ChirpStack | Interne (`6379`) |
| `mosquitto` | Broker MQTT central avec authentification obligatoire et ACL par topic | Interne (`1883`) |
| `chirpstack-gateway-bridge` | Conversion UDP Semtech (`1700`) vers MQTT `eu868/...` | Interne (`1700/udp`) |
| `chirpstack` | Network Server & Application Server LoRaWAN v4 | `8080` |
| `provisioner` | Conteneur d'initialisation *zéro-clic* (mot de passe admin, passerelles, profil, clés) | Tâche ponctuelle |
| `lorawan-sim` | Simulateur de nœuds LoRaWAN Classe A + 2 passerelles + API de contrôle | Interne (`8091`) |
| `zigbee-sim` | Simulateur Coordinateur + nœuds ZCL + cycle de sommeil + API de contrôle | Interne (`8092`) |
| `thread-sim` | Simulateur nœuds Thread IPv6 + serveurs CoAP + API de contrôle | Interne (`8093`) |
| `core-backend` | Collecte MQTT, validation, dédoublonnage, API REST unifiée et flux SSE | `8000` |
| `dashboard` | Interface web temps réel (React + TypeScript + Nginx reverse-proxy SSE) | `3000` |

---

## 3. Démarrage rapide (100 % local, zéro intervention)

### Prérequis
* **Docker** et **Docker Compose** installés sur la machine hôte (aucune dépendance Python ou Node locale requise).

### Lancement en une commande (Windows CMD)

```bat
copy .env.example .env
docker compose up --build -d
```

*(Sous Linux/macOS, remplacer `copy` par `cp .env.example .env`.)*

### Accès aux interfaces
* **Tableau de bord temps réel :** [http://localhost:3000](http://localhost:3000)
* **Documentation interactive de l'API (Swagger) :** [http://localhost:8000/docs](http://localhost:8000/docs)
* **Console d'administration ChirpStack v4 :** [http://localhost:8080](http://localhost:8080) *(identifiants définis dans `.env`)*

---

## 4. Collecte, validation et interrogation unifiée

### Validation des plages physiques
Chaque mesure entrante est contrôlée avant insertion en base et diffusion vers le tableau de bord. Tout dépassement est rejeté, journalisé dans PostgreSQL (`rejected_logs`) et comptabilisé :
* **Température :** `-40.0 °C` à `60.0 °C`
* **Humidité relative :** `0.0 %` à `100.0 %`
* **Pression atmosphérique :** `900.0 hPa` à `1100.0 hPa`
* **Niveau de batterie :** `0 %` à `100 %`

### API d'interrogation à la demande
Un point d'entrée unique permet d'interroger n'importe quel capteur quel que soit son réseau sous-jacent :

```http
POST /api/nodes/{node_id}/query
```

| Réseau cible | Mécanisme déclenché | Délai d'expiration |
| :--- | :--- | :---: |
| **Thread** | Requête directe `CoAP CON GET coap://[ML-EID]:5683/sensor` en IPv6 | `5 s` |
| **Zigbee** | Publication MQTT `zigbee2mqtt/{node_id}/get` (lecture d'attributs ZCL) | `8 s` |
| **LoRaWAN** | Mise en file d'un *Downlink* ChirpStack sur `fPort 10` (livré au prochain *uplink* Classe A) | `90 s` |

---

## 5. Tests et scénarios de robustesse

Des scripts automatisés sont fournis dans `scripts/` pour reproduire les scénarios de validation :

* **Injection de mesures hors plage :** `scripts\test_invalid_payload.bat` (envoie `125.5 °C` sur LoRaWAN et `-85.0 °C` sur Zigbee).
* **Rejeu d'une trame LoRaWAN (`FCnt`) :** `scripts\test_replay_lorawan.bat` (vérifie le rejet anti-rejeu par ChirpStack).
* **Scénarios de robustesse complets :** `scripts\demo_scenarios.bat` (interrogation d'un nœud endormi, arrêt puis reprise d'un nœud, redémarrage à chaud du broker Mosquitto).

---

## 6. Sécurité et périmètre d'exposition

* **Mesures appliquées :** Exclusion de `.env` dans `.gitignore`, rotation automatique du compte administrateur ChirpStack au démarrage, clés `NwkSKey` et `AppSKey` uniques générées dynamiquement par nœud, authentification obligatoire et ACL strictes par topic sur Mosquitto, validation stricte des plages physiques.
* **Surfaces non protégées (environnement local simulé) :** Communications internes HTTP, CoAP et MQTT en clair sur le réseau bridge Docker (sans TLS/DTLS), absence d'authentification sur l'API REST du dashboard, export des clés de session LoRaWAN dans un volume Docker partagé local.