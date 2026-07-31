#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <PZEM004Tv30.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// --- WiFi & Server ---
const char* WIFI_SSID = "THE METHOD ZONE";
const char* WIFI_PASS = "Chabu321";
const char* SERVER_HOST = "smart-meter-foy3.onrender.com";
const int   SERVER_PORT = 443;

// --- Hardware Pins ---
const int RELAY_NON_ESSENTIAL_PIN = 18; // Load 1: Non-Essential Loads (Auto-Trip)
const int RELAY_ESSENTIAL_PIN     = 4;  // Load 2: Essential Loads

// --- Thresholds ---
const float CURRENT_NORMAL_MAX   = 7.0;
const float CURRENT_CRITICAL_MIN = 10.0;

// --- Sensors & Display (16x2 LCD) ---
LiquidCrystal_I2C lcd(0x27, 16, 2);
PZEM004Tv30 pzemPrimary(Serial2, 25, 26);

// --- State ---
float p_voltage = 0, p_current = 0, p_power = 0, p_energy = 0;
bool latchedTrip = false;

// Remote control logic
bool relay1_auto = true; // Non-Essential
bool relay2_auto = true; // Essential

bool relay1_manual_on = true;
bool relay2_manual_on = true;

// --- Timing ---
unsigned long lastSend        = 0;
unsigned long lastCmdPoll     = 1500; 
unsigned long lastWiFiCheck   = 0;
unsigned long lastPageSwitch  = 0;

const unsigned long CMD_POLL_INTERVAL = 3000;  // poll commands every 3s
const unsigned long SEND_INTERVAL     = 3000;  // send data every 3s
const unsigned long PAGE_INTERVAL     = 4000;  // switch LCD display every 4s

int currentPage = 0; // 0 = V & I, 1 = P & Relay Status

// ─── IMPROVED HTTPS HELPERS (STRIPS HEADERS & CHUNKS) ───

String parseResponseBody(String response) {
  int bodyIdx = response.indexOf("\r\n\r\n");
  if (bodyIdx == -1) return response;
  
  String body = response.substring(bodyIdx + 4);
  
  // Clean off chunked encoding bytes if present (e.g., "13\r\n{"command"...}")
  int firstBrace = body.indexOf('{');
  int lastBrace  = body.lastIndexOf('}');
  if (firstBrace >= 0 && lastBrace > firstBrace) {
    return body.substring(firstBrace, lastBrace + 1);
  }
  
  return body;
}

String httpsPost(const char* path, String& json) {
  WiFiClientSecure client;
  client.setInsecure();
  if (!client.connect(SERVER_HOST, SERVER_PORT)) {
    return "";
  }
  String req = "POST " + String(path) + " HTTP/1.1\r\n"
               "Host: " + String(SERVER_HOST) + "\r\n"
               "Content-Type: application/json\r\n"
               "Content-Length: " + String(json.length()) + "\r\n"
               "Connection: close\r\n\r\n"
               + json;
  client.print(req);

  unsigned long timeout = millis() + 5000;
  while (!client.available() && millis() < timeout) delay(10);

  String response = "";
  while (client.available()) response += client.readStringUntil('\n');
  client.stop();
  return parseResponseBody(response);
}

String httpsGet(const char* path) {
  WiFiClientSecure client;
  client.setInsecure();
  if (!client.connect(SERVER_HOST, SERVER_PORT)) return "";

  String req = "GET " + String(path) + " HTTP/1.1\r\n"
               "Host: " + String(SERVER_HOST) + "\r\n"
               "Connection: close\r\n\r\n";
  client.print(req);

  unsigned long timeout = millis() + 5000;
  while (!client.available() && millis() < timeout) delay(10);

  String response = "";
  while (client.available()) response += client.readStringUntil('\n');
  client.stop();

  return parseResponseBody(response);
}

// ─── SETUP ───
void setup() {
  Serial.begin(115200);
  delay(1000);

  // Relays Configuration
  pinMode(RELAY_NON_ESSENTIAL_PIN, OUTPUT);
  pinMode(RELAY_ESSENTIAL_PIN, OUTPUT);
  digitalWrite(RELAY_NON_ESSENTIAL_PIN, LOW);
  digitalWrite(RELAY_ESSENTIAL_PIN, LOW);

  // 16x2 LCD Setup
  Wire.begin(21, 22);
  lcd.init();
  lcd.backlight();
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(" SMART POWER    ");
  lcd.setCursor(0, 1); lcd.print(" METER INIT...  ");

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 15) {
    delay(500);
    attempts++;
  }
  lcd.clear();
}

// ─── LOOP ───
void loop() {
  unsigned long now = millis();

  // WiFi recovery
  if (now - lastWiFiCheck >= 10000) {
    lastWiFiCheck = now;
    if (WiFi.status() != WL_CONNECTED) {
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
  }

  // ─── POLL COMMANDS FROM SERVER ───
  if (now - lastCmdPoll >= CMD_POLL_INTERVAL && WiFi.status() == WL_CONNECTED) {
    lastCmdPoll = now;

    String jsonBody = httpsGet("/api/commands");
    if (jsonBody.length() > 0 && jsonBody != "{\"command\":\"none\"}") {
      Serial.println("CMD JSON: " + jsonBody);

      if (jsonBody.indexOf("\"reset\"") > 0) {
        Serial.println(">>> RESET COMMAND RECEIVED");
        latchedTrip = false;
        relay1_auto = true;
        relay2_auto = true;
        relay1_manual_on = true;
        relay2_manual_on = true;
      }
      else if (jsonBody.indexOf("\"relay\"") > 0) {
        int relayNum = 0;
        int stateOn = -1;

        if (jsonBody.indexOf("\"relay\":1") > 0) relayNum = 1;
        else if (jsonBody.indexOf("\"relay\":2") > 0) relayNum = 2;

        if (jsonBody.indexOf("\"on\"") > 0) stateOn = 1;
        else if (jsonBody.indexOf("\"off\"") > 0) stateOn = 0;

        if (relayNum > 0 && stateOn >= 0) {
          Serial.printf(">>> RELAY %d -> %s\n", relayNum, stateOn ? "ON" : "OFF");
          if (relayNum == 1) { relay1_auto = false; relay1_manual_on = (stateOn == 1); }
          if (relayNum == 2) { relay2_auto = false; relay2_manual_on = (stateOn == 1); }
        }
      }
    }
  }

  // ─── READ SENSORS ───
  float raw_v = pzemPrimary.voltage();
  float raw_i = pzemPrimary.current();
  float raw_p = pzemPrimary.power();
  float raw_e = pzemPrimary.energy();
  p_voltage = isnan(raw_v) ? 0.0 : raw_v;
  p_current = isnan(raw_i) ? 0.0 : raw_i;
  p_power   = isnan(raw_p) ? 0.0 : raw_p;
  p_energy  = isnan(raw_e) ? 0.0 : raw_e;

  // ─── AUTO-TRIP LOGIC ───
  if (p_current > CURRENT_CRITICAL_MIN && relay1_auto) {
    latchedTrip = true;
  }

  bool r1on = relay1_auto ? !latchedTrip : relay1_manual_on; // Non-Essential
  bool r2on = relay2_auto ? true         : relay2_manual_on; // Essential

  digitalWrite(RELAY_NON_ESSENTIAL_PIN, r1on ? LOW : HIGH);
  digitalWrite(RELAY_ESSENTIAL_PIN,     r2on ? LOW : HIGH);

  // ─── LCD DISPLAY (16x2) ───
  if (now - lastPageSwitch >= PAGE_INTERVAL) {
    lastPageSwitch = now;
    currentPage = (currentPage + 1) % 2;
    lcd.clear(); 
  }

  char lineBuf[17];

  if (currentPage == 0) {
    snprintf(lineBuf, sizeof(lineBuf), "V: %5.1f V      ", p_voltage);
    lcd.setCursor(0, 0); lcd.print(lineBuf);

    snprintf(lineBuf, sizeof(lineBuf), "I: %5.2f A      ", p_current);
    lcd.setCursor(0, 1); lcd.print(lineBuf);

  } else {
    snprintf(lineBuf, sizeof(lineBuf), "P: %5.1f W      ", p_power);
    lcd.setCursor(0, 0); lcd.print(lineBuf);

    if (latchedTrip) {
      snprintf(lineBuf, sizeof(lineBuf), "R1:TRIP  R2:%-3s", r2on ? "ON" : "OFF");
    } else {
      snprintf(lineBuf, sizeof(lineBuf), "R1:%-3s   R2:%-3s", r1on ? "ON" : "OFF", r2on ? "ON" : "OFF");
    }
    lcd.setCursor(0, 1); lcd.print(lineBuf);
  }

  // ─── SEND DATA TO SERVER (every 3s) ───
  if (now - lastSend >= SEND_INTERVAL) {
    lastSend = now;

    if (WiFi.status() == WL_CONNECTED) {
      String json = "{"
        "\"primary_voltage\":" + String(p_voltage, 1) + ","
        "\"primary_current\":" + String(p_current, 3) + ","
        "\"primary_power_kw\":" + String(p_power / 1000.0, 3) + ","
        "\"primary_energy\":" + String(p_energy, 2) + ","
        "\"relay1_on\":" + String(r1on ? "true" : "false") + ","
        "\"relay2_on\":" + String(r2on ? "true" : "false") + ","
        "\"latched_trip\":" + String(latchedTrip ? "true" : "false") + ","
        "\"wifi_rssi\":" + String(WiFi.RSSI()) +
        "}";

      httpsPost("/api/upload", json);

      String statusJson = "{"
        "\"relay1_on\":" + String(r1on ? "true" : "false") + ","
        "\"relay2_on\":" + String(r2on ? "true" : "false") + ","
        "\"latched_trip\":" + String(latchedTrip ? "true" : "false") + ","
        "\"wifi_rssi\":" + String(WiFi.RSSI()) +
        "}";
      httpsPost("/api/status", statusJson);
    }

    // Diagnostic Console Output
    Serial.printf("V=%.1f I=%.3f P=%.1f E=%.2f | Non-Essential(18):%s Essential(4):%s | Trip=%s\n",
      p_voltage, p_current, p_power, p_energy,
      r1on ? "ON" : "OFF", r2on ? "ON" : "OFF",
      latchedTrip ? "YES" : "NO");
  }
}