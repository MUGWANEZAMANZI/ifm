/*
 * IFM - Intelligent Fire Monitor
 * ESP32 Firmware
 *
 * Wiring:
 *   DHT11       signal → GPIO 4
 *   MQ-2        A0     → GPIO 34  (analog, ADC1_CH6 — input-only pin)
 *   MQ-2        D0     → GPIO 14  (digital: HIGH=safe, LOW=gas above threshold)
 *   Flame mod.  A0     → GPIO 35  (analog, ADC1_CH7 — input-only pin; lower = more IR)
 *   Flame mod.  D0     → GPIO 18  (digital: HIGH=safe, LOW=flame detected)
 *   All VCC → 3.3 V,  all GND → GND
 *
 * Libraries (install via Arduino Library Manager):
 *   - "DHT sensor library" by Adafruit
 *   - "Arduino_JSON" by Arduino
 *
 * Setup:
 *   1. Set SERVER_URL to your PC local IP  (run `ipconfig` -> IPv4 Address).
 *   2. Allow port 8000 through Windows Firewall.
 *   3. Start server: uvicorn main:app --host 0.0.0.0 --port 8000
 *
 * Note on D0 potentiometer:
 *   Both MQ-2 and Flame modules have a small blue trimmer pot.
 *   Turn it until the D0 LED just turns ON in a safe environment —
 *   that sets the detection threshold for the digital output.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <Arduino_JSON.h>
#include <DHT.h>

// ─── Configuration ─────────────────────────────────────────────────────────
const char* WIFI_SSID     = "HONOR X8d";
const char* WIFI_PASSWORD = "Uwayo Anne";
const char* SERVER_URL    = "http://10.36.76.135:8000/api/data";

// DHT11
#define DHT_PIN      4
#define DHT_TYPE     DHT11

// MQ-2 (gas / smoke sensor)
#define MQ2_A0_PIN   34   // Analog  — ADC1_CH6 (input-only)
#define MQ2_D0_PIN   14   // Digital — HIGH = safe, LOW = gas detected

// Flame sensor (5 mm IR module)
#define FLAME_A0_PIN 35   // Analog  — ADC1_CH7 (input-only); lower ADC = more flame
#define FLAME_D0_PIN 18   // Digital — HIGH = safe, LOW = flame detected

#define SEND_INTERVAL_MS 5000
// ───────────────────────────────────────────────────────────────────────────

DHT dht(DHT_PIN, DHT_TYPE);

void connectWiFi() {
  Serial.print("Connecting to WiFi");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.println("WiFi connected. IP: " + WiFi.localIP().toString());
}

void setup() {
  Serial.begin(115200);
  delay(1000);

  pinMode(MQ2_D0_PIN,   INPUT);
  pinMode(FLAME_D0_PIN, INPUT);
  dht.begin();

  connectWiFi();
  Serial.println("IFM node ready. Sending every " + String(SEND_INTERVAL_MS / 1000) + " s.");
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi lost — reconnecting...");
    connectWiFi();
    return;
  }

  // ── DHT11 ──────────────────────────────────────────────────────────────
  float temperature = dht.readTemperature();
  float humidity    = dht.readHumidity();

  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("DHT11 read failed — sending with temp=-1 humidity=-1");
    temperature = -1.0;
    humidity    = -1.0;
  }

  // ── MQ-2  (A0 + D0) ────────────────────────────────────────────────────
  int gasAnalog  = analogRead(MQ2_A0_PIN);                     // 0–4095
  int gasDigital = (digitalRead(MQ2_D0_PIN) == LOW) ? 1 : 0;  // 1 = gas detected

  // ── Flame sensor (A0 + D0) ─────────────────────────────────────────────
  int flameAnalog  = analogRead(FLAME_A0_PIN);                     // 0–4095 (lower = more flame)
  int flameDigital = (digitalRead(FLAME_D0_PIN) == LOW) ? 1 : 0;  // 1 = flame detected

  // ── JSON payload ────────────────────────────────────────────────────────
  JSONVar doc;
  doc["temperature"]   = temperature;
  doc["humidity"]      = humidity;
  doc["gas_analog"]    = gasAnalog;
  doc["gas_digital"]   = gasDigital;
  doc["flame_analog"]  = flameAnalog;
  doc["flame_digital"] = flameDigital;

  String payload = JSON.stringify(doc);

  // ── POST to FastAPI ─────────────────────────────────────────────────────
  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  http.setTimeout(8000);

  int code = http.POST(payload);

  if (code > 0) {
    String resp = http.getString();
    Serial.printf(
      "[OK %d] T=%.1fC H=%.1f%% | Gas A=%d D=%d | Flame A=%d D=%d | %s\n",
      code, temperature, humidity,
      gasAnalog, gasDigital, flameAnalog, flameDigital,
      resp.c_str()
    );
  } else {
    Serial.printf("[ERR] HTTP %d — check SERVER_URL and that the server is running\n", code);
  }

  http.end();
  delay(SEND_INTERVAL_MS);
}
