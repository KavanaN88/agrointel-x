// EXAMPLE ONLY - NOT TESTED ON HARDWARE. Written to match the API; calibrate and test before trusting any number.
// Board: ESP32 with a capacitive soil-moisture sensor on GPIO34 (analog). Library: ArduinoJson not needed (JSON is built by hand).
#include <WiFi.h>
#include <HTTPClient.h>

const char* WIFI_SSID  = "YOUR_WIFI";
const char* WIFI_PASS  = "YOUR_PASSWORD";
// Use your computer's LAN IP (not localhost) while the backend runs with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
const char* INGEST_URL = "http://192.168.1.10:8000/api/sensors/ingest";
const char* DEVICE_TOKEN = "PASTE_TOKEN_FROM_THE_ADVISOR_PAGE";   // shown once when you register the device

// Calibrate: note the raw value in dry air (RAW_DRY) and with the probe in water (RAW_WET).
const int RAW_DRY = 3200, RAW_WET = 1300;
const int PIN_MOISTURE = 34;
const unsigned long EVERY_MS = 15UL * 60UL * 1000UL;

float moisturePct() {
  long sum = 0; for (int i = 0; i < 16; i++) { sum += analogRead(PIN_MOISTURE); delay(10); }
  float raw = sum / 16.0;
  float pct = (RAW_DRY - raw) * 100.0 / (RAW_DRY - RAW_WET);
  return constrain(pct, 0.0, 100.0);
}

void setup() {
  Serial.begin(115200);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.begin(INGEST_URL);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-Device-Token", DEVICE_TOKEN);
    String body = String("{\"soil_moisture_pct\":") + String(moisturePct(), 1) + "}";
    int code = http.POST(body);
    Serial.printf("POST -> %d\n", code);        // 201 = stored, 401 = wrong token, 422 = value out of range
    http.end();
  }
  delay(EVERY_MS);
}
