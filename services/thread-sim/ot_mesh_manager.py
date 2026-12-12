import asyncio
import json
import os
import random
import subprocess
import time
from datetime import datetime, timezone

import aiocoap
import aiocoap.resource as resource
import paho.mqtt.client as mqtt
import uvicorn
from fastapi import FastAPI, HTTPException

MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "8883"))
MQTT_USER = os.getenv("MQTT_USER", "thread_bridge")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD", "")
MQTT_CA_CERT = os.getenv("MQTT_CA_CERT", "/certs/ca.crt")
IPV6_PREFIX = os.getenv("IPV6_PREFIX", "fd00:db8:1::")
CONTROL_PORT = int(os.getenv("CONTROL_PORT", "8093"))

THREAD_NODES = {
    "th-node-01": {
        "node_id": "th-node-01",
        "ipv6": f"{IPV6_PREFIX}11",
        "role": "Leader",
        "rloc16": "0x0000",
        "battery": 100,
        "active": True,
    },
    "th-node-02": {
        "node_id": "th-node-02",
        "ipv6": f"{IPV6_PREFIX}12",
        "role": "Router",
        "rloc16": "0x0400",
        "battery": 100,
        "active": True,
    },
    "th-node-03": {
        "node_id": "th-node-03",
        "ipv6": f"{IPV6_PREFIX}13",
        "role": "FED",
        "rloc16": "0x0401",
        "battery": 95,
        "active": True,
    },
    "th-node-04": {
        "node_id": "th-node-04",
        "ipv6": f"{IPV6_PREFIX}14",
        "role": "SED (Sleepy)",
        "rloc16": "0x0402",
        "battery": 88,
        "active": True,
    },
}

mqtt_client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2, client_id="thread-border-router-sim"
)


def on_connect(client, userdata, flags, reason_code, properties=None):
    print(f"[Thread MQTT] Connecté au broker MQTT ({reason_code})")


def find_ipv6_interface(prefix: str) -> str:
    """Détecte dynamiquement l'interface réseau attachée au préfixe IPv6 Thread."""
    res = subprocess.run(
        ["ip", "-6", "-o", "addr", "show"],
        capture_output=True,
        text=True,
        check=False,
    )
    for line in res.stdout.splitlines():
        if prefix in line:
            parts = line.split()
            if len(parts) >= 2:
                return parts[1]
    return "eth1"


def configure_ipv6_aliases():
    """Attache les adresses IPv6 stables ML-EID des nœuds Thread sans délai DAD."""
    iface = find_ipv6_interface(IPV6_PREFIX)
    print(f"[Thread] Configuration des alias IPv6 sur l'interface {iface}...")
    for node in THREAD_NODES.values():
        cmd = ["ip", "-6", "addr", "add", f"{node['ipv6']}/64", "dev", iface, "nodad"]
        subprocess.run(cmd, check=False)
    time.sleep(0.5)


def build_thread_payload(
    node: dict, force_invalid: bool = False, is_query: bool = False
) -> dict:
    """Génère une trame JSON conforme au parseur _parse_thread de core-backend."""
    temp = 125.5 if force_invalid else round(random.uniform(20.0, 23.5), 1)
    hum = round(random.uniform(42.0, 58.0), 1)
    press = round(random.uniform(1012.0, 1024.0), 1)
    bat = node["battery"]
    rssi = random.randint(-66, -45)
    snr = round(random.uniform(9.0, 14.5), 1)
    lqi = random.randint(215, 255)

    return {
        "node_id": node["node_id"],
        "network": "thread",
        "ipv6_address": node["ipv6"],
        "thread_role": node["role"],
        "rloc16": node["rloc16"],
        "rssi_dbm": rssi,
        "snr_db": snr,
        "lqi": lqi,
        "measurements": {
            "temperature_c": temp,
            "humidity_pct": hum,
            "pressure_hpa": press,
            "battery_pct": bat,
        },
        "is_query_response": is_query,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def publish_telemetry(node: dict, force_invalid: bool = False):
    payload = build_thread_payload(node, force_invalid=force_invalid, is_query=False)
    topic = f"iot/v1/thread/{node['node_id']}/telemetry"
    mqtt_client.publish(topic, json.dumps(payload), qos=1)
    print(
        f"[Thread MQTT] {node['node_id']} ({node['ipv6']}) -> T={payload['measurements']['temperature_c']}°C"
    )


class ThreadSensorResource(resource.Resource):
    """Ressource CoAP GET /sensor exposée sur l'adresse IPv6 de chaque nœud."""

    def __init__(self, node: dict):
        super().__init__()
        self.node = node

    async def render_get(self, request):
        if not self.node["active"]:
            await asyncio.sleep(10)
            return aiocoap.Message(code=aiocoap.SERVICE_UNAVAILABLE)

        payload = build_thread_payload(self.node, force_invalid=False, is_query=True)
        return aiocoap.Message(
            code=aiocoap.CONTENT,
            payload=json.dumps(payload).encode("utf-8"),
            content_format=50,
        )


async def start_coap_servers():
    """Démarre un serveur CoAP UDP/IPv6 indépendant par nœud Thread."""
    contexts = []
    for node in THREAD_NODES.values():
        site = resource.Site()
        site.add_resource(("sensor",), ThreadSensorResource(node))
        ctx = await aiocoap.Context.create_server_context(
            site, bind=(node["ipv6"], 5683)
        )
        contexts.append(ctx)
        print(
            f"[Thread CoAP] Nœud {node['node_id']} ({node['role']}) en écoute sur coap://[{node['ipv6']}]:5683/sensor"
        )
    return contexts


async def mesh_loop():
    """Démarre les serveurs CoAP et publie la télémétrie périodique des nœuds actifs."""
    await start_coap_servers()
    await asyncio.sleep(2)
    while True:
        for node in THREAD_NODES.values():
            if node["active"]:
                publish_telemetry(node)
        await asyncio.sleep(5)


# --- API HTTP de contrôle pour les scénarios de robustesse (port 8093) ---
control_app = FastAPI(title="Thread Mesh Control API")


def _get_node_or_404(node_id: str) -> dict:
    node = THREAD_NODES.get(node_id)
    if not node:
        raise HTTPException(status_code=404, detail=f"Nœud Thread inconnu : {node_id}")
    return node


@control_app.get("/health")
def health():
    return {"status": "ok", "network": "thread"}


@control_app.post("/control/{node_id}/stop")
@control_app.post("/nodes/{node_id}/stop")
def stop_node(node_id: str):
    node = _get_node_or_404(node_id)
    node["active"] = False
    print(f"[Thread Control] Nœud {node_id} arrêté.")
    return {"status": "stopped", "node_id": node_id}


@control_app.post("/control/{node_id}/start")
@control_app.post("/nodes/{node_id}/start")
def start_node(node_id: str):
    node = _get_node_or_404(node_id)
    node["active"] = True
    publish_telemetry(node)
    print(f"[Thread Control] Nœud {node_id} redémarré.")
    return {"status": "started", "node_id": node_id}


@control_app.post("/control/{node_id}/sleep")
@control_app.post("/nodes/{node_id}/sleep")
def sleep_node(node_id: str):
    node = _get_node_or_404(node_id)
    node["active"] = False
    print(f"[Thread Control] Nœud {node_id} mis en veille.")
    return {"status": "sleeping", "node_id": node_id}


@control_app.post("/control/{node_id}/wake")
@control_app.post("/nodes/{node_id}/wake")
def wake_node(node_id: str):
    node = _get_node_or_404(node_id)
    node["active"] = True
    publish_telemetry(node)
    print(f"[Thread Control] Nœud {node_id} réveillé.")
    return {"status": "awake", "node_id": node_id}


@control_app.post("/control/{node_id}/invalid")
@control_app.post("/nodes/{node_id}/invalid")
def invalid_node(node_id: str):
    node = _get_node_or_404(node_id)
    publish_telemetry(node, force_invalid=True)
    return {"status": "invalid_sent", "node_id": node_id}


async def _run_all():
    config = uvicorn.Config(
        control_app,
        host="0.0.0.0",
        port=CONTROL_PORT,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    await asyncio.gather(server.serve(), mesh_loop())


if __name__ == "__main__":
    configure_ipv6_aliases()
    mqtt_client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    if os.path.exists(MQTT_CA_CERT):
        mqtt_client.tls_set(ca_certs=MQTT_CA_CERT)
    mqtt_client.on_connect = on_connect
    mqtt_client.reconnect_delay_set(min_delay=1, max_delay=10)
    while True:
        try:
            mqtt_client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
            break
        except Exception as exc:
            print(f"[Thread MQTT] Attente du broker Mosquitto : {exc}")
            time.sleep(2)
    mqtt_client.loop_start()
    asyncio.run(_run_all())