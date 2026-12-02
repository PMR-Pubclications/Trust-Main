// Runs the firmware's setup()/loop() on the host with a virtual clock.
// Build: g++ -std=c++17 -Isim/mock sim/sim_main.cpp -o sim/annon_sim && ./sim/annon_sim
#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <cstdio>

MockSerial Serial;
MockWiFi WiFi;
static unsigned long g_now = 0;
unsigned long millis() { return g_now; }
void delay(unsigned long ms) { g_now += ms; }
long random(long lo, long hi) { return lo + (std::rand() % (hi - lo)); }
int esp_now_init() { return ESP_OK; }

#include "../Annon_TacticalBridge.cpp"

int main() {
    setup();
    int transmissions = 0;
    for (int i = 0; i < 20; ++i) {
        uint32_t before = localSequenceCounter;
        loop();
        transmissions += (localSequenceCounter != before);
    }
    std::printf("[SIM] loops=20 transmissions=%d final_seq=%u virtual_ms=%lu\n",
                transmissions, (unsigned)localSequenceCounter, g_now);
    // Rate limiting must hold: first loop transmits (bearing change), then at most one per 2.5s window.
    return (transmissions >= 1 && transmissions <= 6) ? 0 : 1;
}
