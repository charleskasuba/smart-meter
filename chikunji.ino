#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <PZEM004Tv30.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// --- WiFi & Server ---
const char* WIFI_SSID = "THE METHOD ZONE";
const char* WIFI_PASS = "Chabu321+";
const char* SERVER_HOST = "smart-meter-foy3.onrender.com";
const int   SERVER_PORT = 443;

// --- Hardware Pins ---
const int RELAY1_PIN = 18;  // IN1: Critical Loads
const int RELAY2_PIN = 4;   // IN2: Partial Loads
const int RELAY3_PIN = 19;  // IN3: Non-Essential Loads
const int LED1_NORMAL_PIN   = 12; // Green
const int LED2_WARNING_PIN  = 27; // Yellow
const int LED3_CRITICAL_PIN = 14; // Red

// --- Thresholds ---
const float CURRENT_NORMAL_MAX    = 7.0;
const float CURRENT_CRITICAL_MIN  = 10.0;

// --- Sensors & Display ---
LiquidCrystal_I2C lcd(0x27, 20, 4);
PZEM004Tv30 pzemPrimary(Serial2, 25, 26);

// --- State ---
float p_voltage = 0, p_current = 0, p_power = 0, p_energy = 0;
bool latchedTrip = false;

// Remote control: dashboard can override each relay
// true = relay follows auto logic, false = relay manually controlled
bool relay1_auto = true;
bool relay2_auto = true;
bool relay3_auto = true;

// Manual state when not in auto
bool relay1_manual_on = true;
bool relay2_manual_on = true;
bool relay3_manual_on = true;

// --- Timing ---
unsigned long lastSend      = 0;
unsigned long lastCmdPoll   = 0;
unsigned long lastWiFiCheck = 0;
const unsigned long CMD_POLL_INTERVAL  = 3000;  // poll commands every 3s
const unsigned long SEND_INTERVAL      = 3000;  // send data every 3s

// ─── HELPERS ───

String httpsPost(const char* path, String& json) {
  WiFiClientSecure client;
  client.setInsecure();  // skip cert verification for simplicity
  if (!client.connect(SERVER_HOST, SERVER_PORT)) {
    Serial.println("HTTPS connect failed");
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
  return response;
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

  // Extract body (after blank line)
  int bodyIdx = response.indexOf("\r\n\r\n");
  if (bodyIdx > 0) return response.substring(bodyIdx + 4);
  return response;
}

// ─── SETUP ───
void setup() {
  Serial.begin(115200);
  delay(1000);

  pinMode(RELAY1_PIN, OUTPUT);
  pinMode(RELAY2_PIN, OUTPUT);
  pinMode(RELAY3_PIN, OUTPUT);
  digitalWrite(RELAY1_PIN, LOW);
  digitalWrite(RELAY2_PIN, LOW);
  digitalWrite(RELAY3_PIN, LOW);

  pinMode(LED1_NORMAL_PIN, OUTPUT);
  pinMode(LED2_WARNING_PIN, OUTPUT);
  pinMode(LED3_CRITICAL_PIN, OUTPUT);
  digitalWrite(LED1_NORMAL_PIN, HIGH);
  digitalWrite(LED2_WARNING_PIN, LOW);
  digitalWrite(LED3_CRITICAL_PIN, LOW);

  Wire.begin(21, 22);
  lcd.init();
  lcd.backlight();
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print("====================");
  lcd.setCursor(0, 1); lcd.print("  SMART POWER METER ");
  lcd.setCursor(0, 2); lcd.print("  INITIALIZING...   ");
  lcd.setCursor(0, 3); lcd.print("====================");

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

    String resp = httpsGet("/api/commands");
    if (resp.length() > 0) {
      // Parse simple JSON: {"command":"reset"} or {"command":"relay","relay":1,"state":"on"}
      Serial.println("CMD received: " + resp);

      if (resp.indexOf("\"reset\"") > 0) {
        Serial.println(">>> RESET COMMAND RECEIVED");
        latchedTrip = false;
        relay1_auto = true;
        relay2_auto = true;
        relay3_auto = true;
        relay1_manual_on = true;
        relay2_manual_on = true;
        relay3_manual_on = true;
      }
      else if (resp.indexOf("\"relay\"") > 0) {
        // Extract relay number and state
        int relayNum = 0;
        int stateOn = -1;

        if (resp.indexOf("\"relay\":1") > 0) relayNum = 1;
        else if (resp.indexOf("\"relay\":2") > 0) relayNum = 2;
        else if (resp.indexOf("\"relay\":3") > 0) relayNum = 3;

        if (resp.indexOf("\"on\"") > 0) stateOn = 1;
        else if (resp.indexOf("\"off\"") > 0) stateOn = 0;

        if (relayNum > 0 && stateOn >= 0) {
          Serial.printf(">>> RELAY %d -> %s\n", relayNum, stateOn ? "ON" : "OFF");
          // Set manual mode for this relay
          if (relayNum == 1) { relay1_auto = false; relay1_manual_on = (stateOn == 1); }
          if (relayNum == 2) { relay2_auto = false; relay2_manual_on = (stateOn == 1); }
          if (relayNum == 3) { relay3_auto = false; relay3_manual_on = (stateOn == 1); }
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

  // ─── RELAY & LED LOGIC ───
  // Determine LED state first
  String ledState = "normal";

  // Auto-trip: if current exceeds critical AND relay3 is in auto, trip it
  if (p_current > CURRENT_CRITICAL_MIN && relay3_auto) {
    latchedTrip = true;
  }

  // Relay 1 (Critical Loads)
  if (relay1_auto) {
    digitalWrite(RELAY1_PIN, LOW);  // Always ON in auto
  } else {
    digitalWrite(RELAY1_PIN, relay1_manual_on ? LOW : HIGH);
  }

  // Relay 2 (Partial Loads)
  if (relay2_auto) {
    digitalWrite(RELAY2_PIN, LOW);  // Always ON in auto
  } else {
    digitalWrite(RELAY2_PIN, relay2_manual_on ? LOW : HIGH);
  }

  // Relay 3 (Non-Essential Loads)
  if (relay3_auto) {
    if (latchedTrip) {
      digitalWrite(RELAY3_PIN, HIGH);  // OFF - tripped
    } else {
      digitalWrite(RELAY3_PIN, LOW);   // ON
    }
  } else {
    digitalWrite(RELAY3_PIN, relay3_manual_on ? LOW : HIGH);
    // Even in manual, latchedTrip still affects LED display
  }

  // LEDs based on current
  if (latchedTrip || p_current > CURRENT_CRITICAL_MIN) {
    digitalWrite(LED1_NORMAL_PIN, LOW);
    digitalWrite(LED2_WARNING_PIN, LOW);
    digitalWrite(LED3_CRITICAL_PIN, HIGH);
    ledState = "critical";
  } else if (p_current >= CURRENT_NORMAL_MAX) {
    digitalWrite(LED1_NORMAL_PIN, LOW);
    digitalWrite(LED2_WARNING_PIN, HIGH);
    digitalWrite(LED3_CRITICAL_PIN, LOW);
    ledState = "warning";
  } else {
    digitalWrite(LED1_NORMAL_PIN, HIGH);
    digitalWrite(LED2_WARNING_PIN, LOW);
    digitalWrite(LED3_CRITICAL_PIN, LOW);
    ledState = "normal";
  }

  // ─── LCD DISPLAY (every 3s) ───
  if (now - lastSend >= SEND_INTERVAL) {
    lastSend = now;

    char lineBuffer[21];

    // Row 0: Voltage & Current
    snprintf(lineBuffer, sizeof(lineBuffer), "V: %5.1fV | I: %5.2fA", p_voltage, p_current);
    lcd.setCursor(0, 0); lcd.print(lineBuffer);

    // Row 1: Power & Energy
    snprintf(lineBuffer, sizeof(lineBuffer), "P: %5.1fW | E:%5.1fkWh", p_power, p_energy);
    lcd.setCursor(0, 1); lcd.print(lineBuffer);

    // Row 2: Status
    lcd.setCursor(0, 2);
    if (latchedTrip)      lcd.print("STATUS: CRITICAL!   ");
    else if (p_current >= CURRENT_NORMAL_MAX) lcd.print("STATUS: WARNING!    ");
    else                  lcd.print("STATUS: NORMAL      ");

    // Row 3: Relay summary
    bool r1on = relay1_auto ? true : relay1_manual_on;
    bool r2on = relay2_auto ? true : relay2_manual_on;
    bool r3on = relay3_auto ? !latchedTrip : relay3_manual_on;
    snprintf(lineBuffer, sizeof(lineBuffer), "IN1:%s  IN2:%s  IN3:%s",
             r1on ? "ON " : "OFF",
             r2on ? "ON " : "OFF",
             r3on ? "ON " : "OFF");
    lcd.setCursor(0, 3); lcd.print(lineBuffer);

    // ─── SEND DATA TO SERVER ───
    if (WiFi.status() == WL_CONNECTED) {
      bool r1on_state = relay1_auto ? true : relay1_manual_on;
      bool r2on_state = relay2_auto ? true : relay2_manual_on;
      bool r3on_state = relay3_auto ? !latchedTrip : relay3_manual_on;

      String json = "{"
        "\"primary_voltage\":" + String(p_voltage, 1) + ","
        "\"primary_current\":" + String(p_current, 3) + ","
        "\"primary_power_kw\":" + String(p_power / 1000.0, 3) + ","
        "\"primary_energy\":" + String(p_energy, 2) + ","
        "\"relay3_tripped\":" + String(latchedTrip ? "true" : "false") + ","
        "\"relay1_on\":" + String(r1on_state ? "true" : "false") + ","
        "\"relay2_on\":" + String(r2on_state ? "true" : "false") + ","
        "\"relay3_on\":" + String(r3on_state ? "true" : "false") + ","
        "\"led_state\":\"" + ledState + "\","
        "\"latched_trip\":" + String(latchedTrip ? "true" : "false") + ","
        "\"wifi_rssi\":" + String(WiFi.RSSI()) +
        "}";

      String resp = httpsPost("/api/upload", json);
      if (resp.length() > 0) {
        Serial.printf("API [%d]: %s\n", resp.indexOf("200") > 0 ? 200 : 0, resp.substring(0, 80).c_str());
      }

      // Also post status separately for quick relay updates
      String statusJson = "{"
        "\"relay1_on\":" + String(r1on_state ? "true" : "false") + ","
        "\"relay2_on\":" + String(r2on_state ? "true" : "false") + ","
        "\"relay3_on\":" + String(r3on_state ? "true" : "false") + ","
        "\"led_normal\":" + String(ledState == "normal" ? "true" : "false") + ","
        "\"led_warning\":" + String(ledState == "warning" ? "true" : "false") + ","
        "\"led_critical\":" + String(ledState == "critical" ? "true" : "false") + ","
        "\"latched_trip\":" + String(latchedTrip ? "true" : "false") + ","
        "\"wifi_rssi\":" + String(WiFi.RSSI()) +
        "}";
      httpsPost("/api/status", statusJson);
    }

    // Diagnostic
    Serial.printf("V=%.1f I=%.3f P=%.1f E=%.2kWh | LED=%s | IN1:%s IN2:%s IN3:%s | Trip=%s\n",
      p_voltage, p_current, p_power, p_energy, ledState.c_str(),
      r1on ? "ON" : "OFF", r2on ? "ON" : "OFF", r3on ? "ON" : "OFF",
      latchedTrip ? "YES" : "no");
  }
}
