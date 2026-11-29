/**
 * @file    screens.h
 * @brief   Pictures for the 20x20 curtain. Each function draws one complete
 *          frame (it clears the frame first).
 *
 * The curtain is slow (one picture takes ~3.5 s over Bluetooth) and has no
 * per-pixel brightness, so the pictures are simple, static and bold:
 * no seconds, no scrolling text, no anti-aliasing.
 */
#pragma once

#include <stdint.h>
#include <time.h>
#include "frame.h"
#include "adsb.h"
#include "settings.h"
#include "forecast.h"

namespace Screens {

  /// HH:MM in 4x7 digits (and the date below when enabled).
  /// local == nullptr -> time not known yet ("--:--").
  void clock(Frame& f, const struct tm* local, const Settings::Values& cfg);

  /// Aircraft icon turned to its ground track (north = up), coloured by
  /// altitude or with a fixed colour. a == nullptr -> "no aircraft" picture.
  void plane(Frame& f, const Aircraft* a, const Settings::Values& cfg);

  /// Weather now: icon + temperature. f == nullptr -> waiting picture.
  void forecast(Frame& f, const Weather::Forecast* fc);

  /// Radar around home (20x20 grid pixels ≈ 120x120 km), home = white pixel.
  /// grid == nullptr -> map only.
  void radar(Frame& f, const uint8_t* grid, const Settings::Values& cfg);

  /// WiFi set-up access point is open ("AP" + WiFi sign).
  void setupAp(Frame& f);

  /// Connecting to the home WiFi.
  void connecting(Frame& f);

  /// Home WiFi connected ("OK" + WiFi sign).
  void connected(Frame& f);

  /// Test picture: 20 colour columns + white frame (web "Test" button).
  void test(Frame& f);

  /// Colour for a temperature (cold blue ... hot red).
  uint8_t tempColor(float c);

  /// Colour for an altitude in metres (low red ... high cyan).
  uint8_t altitudeColor(float m);

}  // namespace Screens
