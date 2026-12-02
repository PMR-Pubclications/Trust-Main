#pragma once
#define WIFI_STA 1
struct MockWiFi { void mode(int) {} };
extern MockWiFi WiFi;
