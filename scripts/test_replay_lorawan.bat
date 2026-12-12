@echo off
echo ================================================================
echo TEST ANTI-REJEU LORAWAN (FCnt) ET DEDOUBLONNAGE MQTT (QoS 1)
echo ================================================================
echo.
echo === COMPTEURS AVANT LE TEST ===
docker compose exec -T core-backend python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/counters').read().decode())"
echo.
echo [1/2] Rejeu d'une trame LoRaWAN avec ancien compteur FCnt=1 vers ChirpStack...
docker compose exec -T thread-sim python -c "import socket, base64, json; gw=bytes.fromhex('aa555a0000000101'); raw=base64.b64encode(bytes.fromhex('400103020100010001aabbccddeeff11223344')).decode(); pkt=b'\x02\xaa\xbb\x00'+gw+json.dumps({'rxpk':[{'tmst':123456,'freq':868.1,'chan':0,'rfch':0,'stat':1,'modu':'LORA','datr':'SF7BW125','codr':'4/5','rssi':-75,'lsnr':8.5,'size':19,'data':raw}]}).encode(); s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.sendto(pkt,('chirpstack-gateway-bridge',1700)); s.close(); print('Trame LoRaWAN rejouee (FCnt=1) envoyee a chirpstack-gateway-bridge:1700 -> rejetee par ChirpStack.')"
timeout /t 2 /nobreak > nul
echo.
echo [2/2] Simulation d'un doublon MQTT QoS 1 (emission identique double)...
docker compose exec -T thread-sim python -c "import os, json, time, paho.mqtt.client as mqtt; c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='dup-tester'); c.username_pw_set(os.getenv('MQTT_USER','thread_bridge'), os.getenv('MQTT_PASSWORD','')); c.tls_set(ca_certs=os.getenv('MQTT_CA_CERT','/certs/ca.crt')); c.connect(os.getenv('MQTT_HOST','mosquitto'), int(os.getenv('MQTT_PORT','8883')), 30); c.loop_start(); time.sleep(0.5); payload=json.dumps({'node_id':'th-node-01','network':'thread','ipv6_address':'fd00:db8:1::11','thread_role':'Leader','rloc16':'0x0000','rssi_dbm':-52,'snr_db':12.0,'measurements':{'temperature_c':21.7,'humidity_pct':50.0,'pressure_hpa':1018.0,'battery_pct':100}}); [time.sleep(0.05) for _ in iter(lambda: (time.time()-int(time.time()))>0.2, False)]; c.publish('iot/v1/thread/th-node-01/telemetry', payload, qos=1); time.sleep(0.05); c.publish('iot/v1/thread/th-node-01/telemetry', payload, qos=1).wait_for_publish(); time.sleep(0.5); c.loop_stop(); c.disconnect(); print('Double publication MQTTS effectuee -> doublon ecarte par core-backend.')"
timeout /t 2 /nobreak > nul
echo.
echo === COMPTEURS APRES LE TEST (deduplicated_count incremente) ===
docker compose exec -T core-backend python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/counters').read().decode())"
pause