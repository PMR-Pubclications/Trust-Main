// Host-side mock of the Arduino core, enough to run Annon_TacticalBridge.cpp off-target.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>

class String {
public:
    String() {}
    String(const char *c) : s_(c) {}
    String(int v) : s_(std::to_string(v)) {}
    String operator+(const String &o) const { String r; r.s_ = s_ + o.s_; return r; }
    String operator+(const char *o) const { String r; r.s_ = s_ + o; return r; }
    friend String operator+(const char *a, const String &b) { String r; r.s_ = std::string(a) + b.s_; return r; }
    String &operator=(const char *c) { s_ = c; return *this; }
    const char *c_str() const { return s_.c_str(); }
private:
    std::string s_;
};

struct MockSerial {
    void begin(unsigned long) {}
    void print(const char *v) { std::printf("%s", v); }
    void print(const String &v) { std::printf("%s", v.c_str()); }
    void print(unsigned char v) { std::printf("%u", (unsigned)v); }
    void print(unsigned long v) { std::printf("%lu", v); }
    void print(unsigned int v) { std::printf("%u", v); }
    void println(const char *v) { std::printf("%s\n", v); }
    void println(const String &v) { std::printf("%s\n", v.c_str()); }
};
extern MockSerial Serial;

unsigned long millis();
void delay(unsigned long ms);
long random(long lo, long hi);
using std::abs;
