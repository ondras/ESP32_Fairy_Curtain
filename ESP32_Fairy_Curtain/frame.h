/**
 * @file    frame.h
 * @brief   One 20x20 picture for the curtain and simple drawing helpers.
 *
 * A pixel is not RGB but the curtain's own colour byte (config.h):
 *   0..180 = hue / 2, PX_WHITE = 255, PX_OFF = 254.
 * Coordinates: x = 0 left, y = 0 top, as seen by the viewer. Mounting
 * corrections (rotation, flips) are applied only when the picture is sent
 * (FairyBle), never here.
 */
#pragma once

#include <stdint.h>
#include <string.h>
#include "config.h"

struct Frame {
  uint8_t px[CURTAIN_PIXELS];

  void    clear(uint8_t c = PX_OFF) { memset(px, c, sizeof(px)); }
  void    set(int x, int y, uint8_t c) {
    if (x >= 0 && y >= 0 && x < CURTAIN_W && y < CURTAIN_H) px[y * CURTAIN_W + x] = c;
  }
  uint8_t get(int x, int y) const {
    return (x >= 0 && y >= 0 && x < CURTAIN_W && y < CURTAIN_H) ? px[y * CURTAIN_W + x] : PX_OFF;
  }
  bool operator==(const Frame& o) const { return memcmp(px, o.px, sizeof(px)) == 0; }
  bool operator!=(const Frame& o) const { return !(*this == o); }
};

namespace Draw {

  /// Is the byte a colour the curtain accepts?
  inline bool validColor(uint8_t c) { return c <= 180 || c == PX_OFF || c == PX_WHITE; }

  /// RGB -> nearest curtain colour (hue only; dark = off, grey = white).
  uint8_t fromRgb(uint8_t r, uint8_t g, uint8_t b);

  /// Approximate RGB of a curtain colour (web preview, tests).
  void toRgb(uint8_t c, uint8_t* r, uint8_t* g, uint8_t* b);

  void fillRect(Frame& f, int x, int y, int w, int h, uint8_t c);

  /// Small 3x5 font: digits, '-', '+', '.', ':', degree sign as '*',
  /// and the capitals A B C E F I K L N O P R S T W.
  /// Returns the width of the text in pixels (1 px gap between characters).
  int  text3x5(Frame& f, int x, int y, const char* s, uint8_t c);
  int  text3x5Width(const char* s);

  /// Large 3x7 digits for the clock (only '0'..'9', anything else = dash).
  void digit3x7(Frame& f, int x, int y, char d, uint8_t c);

  /// Mounting correction: rotate clockwise by rot (0/90/180/270), then flip.
  void transform(const Frame& in, Frame& out, uint16_t rot, bool flipH, bool flipV);

}  // namespace Draw
