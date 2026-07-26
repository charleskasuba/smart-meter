#include <WiFi.h>
#include <HTTPClient.h>
#include <PZEM004Tv30.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// --- WiFi & Server Configurations ---
const char* WIFI_SSID = "THE METHOD ZONE";
const char* WIFI_PASS = "Chabu321";
const char* SERVER_URL = "https://machine-learning-transformer-health.onrender.com/api/upload";

// --- Hardware Pin Definitions ---
const int RELAY1_PIN = 18; // Relay 1 (G18)
const int RELAY2_PIN = 4;  // Relay 2 (G4 / IN2)
const int RELAY3_PIN = 19; // Relay 3 (G19 / Load Protection)

// --- LED Pin Definitions ---
const int LED_NORMAL_PIN   = 12; // Green LED
const int LED_WARNING_PIN  = 13; // Yellow LED
const int LED_CRITICAL_PIN = 14; // Red LED

// --- Current Thresholds (Amperes) ---
const float CURRENT_WARNING_THRESHOLD  = 6.5; // Warning at 6.5A
const float CURRENT_CRITICAL_THRESHOLD = 10.0; // Relay trip at 10.0A

// --- Sensor & Display Instantiations ---
LiquidCrystal_I2C lcd(0x27, 16, 2); 
PZEM004Tv30 pzemPrimary(Serial2, 25, 26); // TX=25, RX=26

// --- Global Variables ---
float p_voltage = 0, p_current = 0, p_power = 0, p_energy = 0, p_pf = 0;
bool toggleScreen = false; 

// --- Timing Variables ---
unsigned long lastSend = 0;
unsigned long lastWiFiCheck = 0;

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("\n==============================================");
  Serial.println("SMART METER CORE INITIALIZED");
  Serial.println("==============================================");

  // Initialize Relays (Active LOW)
  pinMode(RELAY1_PIN, OUTPUT);
  pinMode(RELAY2_PIN, OUTPUT);
  pinMode(RELAY3_PIN, OUTPUT);
  
  digitalWrite(RELAY1_PIN, LOW); // Relay 1 ON
  digitalWrite(RELAY2_PIN, LOW); // Relay 2 ON
  digitalWrite(RELAY3_PIN, LOW); // Relay 3 ON (Active by default)

  // Initialize LEDs
  pinMode(LED_NORMAL_PIN, OUTPUT);
  pinMode(LED_WARNING_PIN, OUTPUT);
  pinMode(LED_CRITICAL_PIN, OUTPUT);

  // Initial LED State
  digitalWrite(LED_NORMAL_PIN, HIGH);
  digitalWrite(LED_WARNING_PIN, LOW);
  digitalWrite(LED_CRITICAL_PIN, LOW);

  // Initialize LCD
  Wire.begin(21, 22); 
  lcd.init();
  lcd.backlight();
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Smart Meter");
  lcd.setCursor(0, 1);
  lcd.print("Initializing...");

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

void loop() {
  unsigned long now = millis();

  // --- SAFE WIFI RECOVERY ---
  if (now - lastWiFiCheck >= 10000) {
    lastWiFiCheck = now;
    if (WiFi.status() != WL_CONNECTED) {
      Serial.println("⚠️ Wi-Fi disconnected. Attempting safe reconnect...");
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
  }

  // Ensure Base Relays Remain Active
  digitalWrite(RELAY1_PIN, LOW);
  digitalWrite(RELAY2_PIN, LOW);

  // --- DATA SAMPLING & API DELIVERY (Every 3 seconds) ---
  if (now - lastSend >= 3000) {
    lastSend = now;

    // Read Primary Mains from PZEM
    float raw_v = pzemPrimary.voltage();
    float raw_i = pzemPrimary.current();
    float raw_p = pzemPrimary.power();
    float raw_e = pzemPrimary.energy();
    float raw_pf = pzemPrimary.pf();
    
    // Assign values safely
    p_voltage = isnan(raw_v) ? 0.0 : raw_v;
    p_current = isnan(raw_i) ? 0.0 : raw_i;
    p_power   = isnan(raw_p) ? 0.0 : raw_p;
    p_energy  = isnan(raw_e) ? 0.0 : raw_e;
    p_pf      = isnan(raw_pf) ? 0.0 : raw_pf;

    // --- CURRENT MONITORING & RELAY 3 / LED LOGIC ---
    if (p_current >= CURRENT_CRITICAL_THRESHOLD) {
      // 🔴 CRITICAL SHUTDOWN STATE (>= 10.0A)
      digitalWrite(RELAY3_PIN, HIGH);       // Relay 3 OFF (Trip Load)
      digitalWrite(LED_NORMAL_PIN, LOW);
      digitalWrite(LED_WARNING_PIN, LOW);
      digitalWrite(LED_CRITICAL_PIN, HIGH);  // Red LED ON
      Serial.println("🚨 CRITICAL OVERCURRENT DETECTED! Relay 3 OFF.");
    } 
    else if (p_current >= CURRENT_WARNING_THRESHOLD) {
      // 🟡 WARNING / ABNORMAL STATE (6.5A - 9.99A)
      digitalWrite(RELAY3_PIN, LOW);        // Relay 3 ON (Load connected)
      digitalWrite(LED_NORMAL_PIN, LOW);
      digitalWrite(LED_WARNING_PIN, HIGH);  // Yellow LED ON
      digitalWrite(LED_CRITICAL_PIN, LOW);
      Serial.println("⚠️ WARNING: High current threshold exceeded!");
    } 
    else {
      // 🟢 NORMAL STATE (< 6.5A)
      digitalWrite(RELAY3_PIN, LOW);        // Relay 3 ON (Load connected)
      digitalWrite(LED_NORMAL_PIN, HIGH);   // Green LED ON
      digitalWrite(LED_WARNING_PIN, LOW);
      digitalWrite(LED_CRITICAL_PIN, LOW);
    }

    // --- LCD DISPLAY UPDATE (16x2) ---
    char rowBuffer[17];
    lcd.clear();

    if (p_current >= CURRENT_CRITICAL_THRESHOLD) {
      // Override LCD line 2 with Critical Warning if tripped
      snprintf(rowBuffer, sizeof(rowBuffer), "Curr:  %5.2f A", p_current);
      lcd.setCursor(0, 0);
      lcd.print(rowBuffer);
      lcd.setCursor(0, 1);
      lcd.print("CRITICAL TRIP!  ");
    } 
    else if (p_current >= CURRENT_WARNING_THRESHOLD) {
      // Override LCD line 2 with Warning Alert
      snprintf(rowBuffer, sizeof(rowBuffer), "Curr:  %5.2f A", p_current);
      lcd.setCursor(0, 0);
      lcd.print(rowBuffer);
      lcd.setCursor(0, 1);
      lcd.print("WARNING: HIGH I ");
    } 
    else {
      // Standard Alternating Pages
      if (!toggleScreen) {
        // Page 1: Voltage & Current
        snprintf(rowBuffer, sizeof(rowBuffer), "Volts: %5.1f V", p_voltage);
        lcd.setCursor(0, 0);
        lcd.print(rowBuffer);

        snprintf(rowBuffer, sizeof(rowBuffer), "Curr:  %5.2f A", p_current);
        lcd.setCursor(0, 1);
        lcd.print(rowBuffer);
      } else {
        // Page 2: Power & Power Factor
        snprintf(rowBuffer, sizeof(rowBuffer), "Power: %5.1f W", p_power);
        lcd.setCursor(0, 0);
        lcd.print(rowBuffer);

        snprintf(rowBuffer, sizeof(rowBuffer), "PF:    %5.2f  ", p_pf);
        lcd.setCursor(0, 1);
        lcd.print(rowBuffer);
      }
      toggleScreen = !toggleScreen;
    }

    // --- PRINT DIAGNOSTIC REPORT ---
    Serial.println("\n--- SMART METER DIAGNOSTIC REPORT ---");
    Serial.printf("Primary Side (PZEM): V=%.1fV | I=%.3fA | P=%.1fW | Energy=%.2fkWh | PF=%.2f\n", 
                  p_voltage, p_current, p_power, p_energy, p_pf);
    Serial.printf("Relay 3 Status: %s | LED State: %s\n", 
                  (p_current >= CURRENT_CRITICAL_THRESHOLD) ? "TRIPPED (OFF)" : "ACTIVE (ON)",
                  (p_current >= CURRENT_CRITICAL_THRESHOLD) ? "RED (CRITICAL)" : 
                  (p_current >= CURRENT_WARNING_THRESHOLD) ? "YELLOW (WARNING)" : "GREEN (NORMAL)");
    Serial.println("-------------------------------------------------");

    // Send API Payload
    if (WiFi.status() == WL_CONNECTED) {
      float p_power_kw = p_power / 1000.0;

      String json = "{\"primary_voltage\":" + String(p_voltage, 1)
        + ",\"primary_current\":" + String(p_current, 3)
        + ",\"primary_power_kw\":" + String(p_power_kw, 3)
        + ",\"primary_pf\":" + String(p_pf, 2)
        + ",\"relay3_tripped\":" + String((p_current >= CURRENT_CRITICAL_THRESHOLD) ? "true" : "false")
        + "}";

      HTTPClient http;
      http.begin(SERVER_URL);
      http.addHeader("Content-Type", "application/json");
      int httpResponseCode = http.POST(json);
      if (httpResponseCode > 0) {
        Serial.printf("📤 API Response [%d]: %s\n", httpResponseCode, http.getString().c_str());
      } else {
        Serial.printf("📤 API Error: %d\n", httpResponseCode);
      }
      http.end();
    } else {
      Serial.println("⚠️ API skipped: Wi-Fi offline");
    }
  }
}