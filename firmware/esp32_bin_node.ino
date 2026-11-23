// WasteGrid bin node - ESP32 + HC-SR04 ultrasonic sensor (+ optional DS18B20 / battery divider).
// NOT tested on real hardware - it is a reference sketch showing exactly what the server expects.
// Wiring: HC-SR04 TRIG -> GPIO 5, ECHO -> GPIO 18 (use a voltage divider: ECHO is 5 V), VCC -> 5 V, GND -> GND.
// Mount the sensor under the lid, pointing down. DEPTH_CM on the server must equal the sensor-to-floor distance.
#include <WiFi.h>
#include <HTTPClient.h>

const char* WIFI_SSID  = "YOUR_WIFI";
const char* WIFI_PASS  = "YOUR_PASSWORD";
const char* SERVER     = "http://192.168.1.10:5000";   // the PC running app.py
const char* DEVICE_KEY = "dev-device-key";             // same as WASTEGRID_DEVICE_KEY on the server
const char* BIN_ID     = "BIN-014";
const int TRIG = 5, ECHO = 18;
const unsigned long SEND_EVERY_MS = 5UL * 60UL * 1000UL;  // 5 minutes (use deep sleep on battery)

float readDistanceCm() {
  float samples[5];
  for (int i = 0; i < 5; i++) {                     // median of 5 readings rejects spikes
    digitalWrite(TRIG, LOW); delayMicroseconds(3);
    digitalWrite(TRIG, HIGH); delayMicroseconds(10);
    digitalWrite(TRIG, LOW);
    long us = pulseIn(ECHO, HIGH, 30000);
    samples[i] = us * 0.0343f / 2.0f;
    delay(60);
  }
  for (int i = 0; i < 4; i++) for (int j = i + 1; j < 5; j++) if (samples[j] < samples[i]) { float t = samples[i]; samples[i] = samples[j]; samples[j] = t; }
  return samples[2];
}

void setup() {
  Serial.begin(115200);
  pinMode(TRIG, OUTPUT); pinMode(ECHO, INPUT);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
}

void loop() {
  float d = readDistanceCm();
  HTTPClient http;
  http.begin(String(SERVER) + "/api/ingest");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  String body = String("{\"bin_id\":\"") + BIN_ID + "\",\"distance_cm\":" + String(d, 1) + "}";
  int code = http.POST(body);
  Serial.printf("distance %.1f cm -> HTTP %d\n", d, code);
  http.end();
  delay(SEND_EVERY_MS);
}
