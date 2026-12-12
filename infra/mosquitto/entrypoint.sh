#!/bin/sh
set -e

CERT_DIR="/mosquitto/certs"
mkdir -p "$CERT_DIR"

if [ ! -f "$CERT_DIR/ca.crt" ] || [ ! -f "$CERT_DIR/server.crt" ]; then
    openssl req -new -x509 -days 3650 -nodes \
        -subj "/CN=URCA-IoT-MQTT-CA" \
        -keyout "$CERT_DIR/ca.key" \
        -out "$CERT_DIR/ca.crt"

    openssl req -new -nodes \
        -subj "/CN=mosquitto" \
        -keyout "$CERT_DIR/server.key" \
        -out "$CERT_DIR/server.csr"

    printf "subjectAltName=DNS:mosquitto,DNS:localhost\n" > "$CERT_DIR/extfile.cnf"

    openssl x509 -req -in "$CERT_DIR/server.csr" \
        -CA "$CERT_DIR/ca.crt" -CAkey "$CERT_DIR/ca.key" -CAcreateserial \
        -out "$CERT_DIR/server.crt" -days 3650 \
        -extfile "$CERT_DIR/extfile.cnf"

    rm -f "$CERT_DIR/server.csr" "$CERT_DIR/ca.key" "$CERT_DIR/extfile.cnf"
    chmod 644 "$CERT_DIR/ca.crt" "$CERT_DIR/server.crt"
    chmod 640 "$CERT_DIR/server.key"
    chown -R mosquitto:mosquitto "$CERT_DIR"
fi

PASSWD_FILE="/mosquitto/config/passwd"
rm -f "$PASSWD_FILE"

mosquitto_passwd -b -c "$PASSWD_FILE" chirpstack "$MQTT_CHIRPSTACK_PASSWORD"
mosquitto_passwd -b "$PASSWD_FILE" zigbee_coord "$MQTT_ZIGBEE_PASSWORD"
mosquitto_passwd -b "$PASSWD_FILE" thread_bridge "$MQTT_THREAD_PASSWORD"
mosquitto_passwd -b "$PASSWD_FILE" core_backend "$MQTT_BACKEND_PASSWORD"

chown mosquitto:mosquitto "$PASSWD_FILE"
chmod 0700 "$PASSWD_FILE"

exec /usr/sbin/mosquitto -c /mosquitto/config/mosquitto.conf