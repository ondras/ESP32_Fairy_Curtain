"""20×20 row-major curtain screens. Read the original artwork and fonts once."""

from bisect import bisect_right
from functools import lru_cache
from math import cos, radians, sin
from pathlib import Path
import re

from PIL import Image, ImageDraw


SOURCE = Path(__file__).resolve().parents[1] / 'ESP32_Fairy_Curtain'
OFF, WHITE = 254, 255
BLANK = bytes([OFF]) * 400
TEST = bytes([WHITE]) * 20 + bytes(range(0, 180, 9)) * 18 + bytes([WHITE]) * 20


def read_asset(filename, declaration):
	source = (SOURCE / filename).read_text(encoding='utf-8')
	return source.split(declaration + ' = {', 1)[1].split('};', 1)[0]


def bits(row):
	return [int(value, 2) for value in re.findall(r'0b[01]+', row)]


FONT = {ch: bits(row) for ch, row in re.findall(r"\{'(.)', G\(([^)]+)\)", read_asset('frame.cpp', 'FONT3x5[]'))}
DIGITS = [bits(row) for row in re.findall(r'\{([^}]+)\}', read_asset('frame.cpp', 'FONT3x7[10][7]'))]
COLORS = dict(zip('.WROYLGTBVP', (OFF, WHITE, 0, 15, 30, 45, 60, 90, 120, 140, 160)))
ART = []
for cs, en, rows in re.findall(r'\{\s*"([^"]+)",\s*"([^"]+)",\s*\{([^}]+)\}', read_asset('motifs.cpp', 'BUILTIN[]')):
	pixels = bytes(COLORS[ch] for row in re.findall(r'"([^"]+)"', rows) for ch in row)
	if len(pixels) != 400:
		raise ValueError(f'Bad motif: {cs}')
	ART.append((cs, en, pixels))


def glyph(draw, rows, x, y, color, scale=1):
	for j, row in enumerate(rows):
		for i in range(3):
			if row & (4 >> i):
				left, top = x + i * scale, y + j * scale
				draw.rectangle((left, top, left + scale - 1, top + scale - 1), fill=color)


def text(draw, value, y, color):
	width = sum(2 if ch == '.' else 4 for ch in value) - 1
	x = (21 - width) // 2
	for ch in value:
		if ch == '.':
			draw.point((x, y + 4), fill=color)
			x += 2
		else:
			glyph(draw, FONT[ch], x, y, color)
			x += 4


def builtin(key, lang, now):
	if key < len(ART):
		cs, en, px = ART[key]
		return {'id': key, 'name': en if lang == 'en' else cs, 'px': px}
	image = Image.new('L', (20, 20), OFF)
	draw = ImageDraw.Draw(image)
	glyph(draw, FONT['P'], 3, 1, 0, 2)
	glyph(draw, FONT['F'], 11, 1, 0, 2)
	text(draw, str(now.year + (now.month == 12)), 13, 30)
	draw.point([(0, 0), (18, 1), (1, 11), (19, 10), (0, 19), (18, 19), (9, 11)], fill=WHITE)
	return {'id': key, 'name': 'PF', 'px': image.tobytes()}


def clock(now, cfg):
	image = Image.new('L', (20, 20), OFF)
	draw = ImageDraw.Draw(image)
	y = 3 if cfg['clockDate'] else 6
	color = cfg['clockCol']
	for x, ch in zip((1, 5, 12, 16), now.strftime('%H%M')):
		glyph(draw, DIGITS[int(ch)], x, y, color)
	for dy in (2, 4):
		draw.line((9, y + dy, 10, y + dy), fill=color)
	if cfg['clockDate']:
		text(draw, f'{now.day}.{now.month}', 13, cfg['dateCol'])
	return image.tobytes()


def aircraft(plane, cfg):
	image = Image.new('L', (20, 20), OFF)
	draw = ImageDraw.Draw(image)
	if not plane:
		text(draw, '--', 7, WHITE)
	else:
		color = cfg['planeCol']
		if cfg['planeColAlt']:
			color = (0, 15, 30, 60, 90)[bisect_right((1000, 3000, 6000, 9000), plane['altM'])]
		outline = [(0,-9.6), (.9,-8.3), (1,-3.2), (9.2,1.4), (9.2,2.8), (1,.6), (.9,5.4), (3.8,7.8), (3.8,9), (0,8.4)]
		outline += [(-x, y) for x, y in reversed(outline[1:-1])]
		a = radians(plane['track'])
		draw.polygon([(10 + x*cos(a) - y*sin(a), 10 + x*sin(a) + y*cos(a)) for x,y in outline], fill=color)
	return image.tobytes()


def forecast(data):
	image = Image.new('L', (20, 20), OFF)
	draw = ImageDraw.Draw(image)
	if not data:
		text(draw, '--', 7, WHITE)
		return image.tobytes()
	code = data['code']
	if code <= 2:
		x = 7 if code == 2 else 10
		draw.ellipse((x-4,2,x+4,10), fill=30 if data['day'] else WHITE)
		if data['day']:
			for angle in range(0, 360, 45):
				draw.point((round(x+6*cos(radians(angle))), round(6+6*sin(radians(angle)))), fill=30)
		else:
			draw.ellipse((x,1,x+6,7), fill=OFF)
	if code in (45, 48):
		for y in (2, 5, 8, 11):
			draw.line((3,y,16,y), fill=WHITE)
	elif code >= 2:
		for box in [(3,4,10,9), (7,1,14,9), (11,4,17,9)]:
			draw.ellipse(box, fill=WHITE)
		if code >= 51:
			snow = 71 <= code <= 77 or code in (85, 86)
			for x in (5, 9, 14):
				draw.line((x,11,x-int(not snow),12), fill=WHITE if snow else 90 if code < 60 else 120)
		if code >= 95:
			draw.line([(12,8),(9,10),(12,10),(9,13)], fill=30)
	temp = data['temp']
	color = (140, 120, 90, 60, 30, 15, 0)[bisect_right((-10,0,10,20,25,30), temp)]
	text(draw, f'{round(temp)}*', 15, color)
	return image.tobytes()


@lru_cache(maxsize=8)
def mount(frame, rotation, flip_h, flip_v):
	image = Image.frombytes('L', (20, 20), frame).rotate(-rotation)
	if flip_h:
		image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
	if flip_v:
		image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
	return image.tobytes()
