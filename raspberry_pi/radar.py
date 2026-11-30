"""Decode the latest ČHMÚ composite or RainViewer tiles in Web Mercator."""

import asyncio
import colorsys
from datetime import datetime, timezone
from io import BytesIO
import math
import re

import numpy as np
from PIL import Image

from screens import OFF, WHITE, read_asset


CHMU = 'https://opendata.chmi.cz/meteorology/weather/radar/composite/maxz/'
RGB = [tuple(map(int, re.findall(r'\d+', row))) for row in re.findall(r'\{([^}]+)\}', read_asset('radar_palette.h', 'RGB[LEVELS][3]'))]
HUES = np.array([OFF] + [round(colorsys.rgb_to_hsv(*rgb)[0]*180) if len(set(rgb)) > 1 else WHITE for rgb in RGB], dtype='uint8')
BORDER = re.findall(r'"([.#:]+)"', read_asset('radar_map.cpp', 'ROWS[HEIGHT]'))
RV = [bytes.fromhex(color) for color in re.findall(r'0x([a-f0-9]{8})', read_asset('rainviewer.cpp', 'RV_RAIN[]'))]
SCALE = 685.18815
WEST = 0.21076842
NORTH = 1.03923363


def merc(lat):
	return math.asinh(math.tan(math.radians(lat)))


def origin(cfg):
	return (math.floor(1 + SCALE*(math.radians(cfg['lon'])-WEST)) - 10,
	        math.floor(1 + SCALE*(NORTH-merc(cfg['lat']))) - 10)


def render(levels, cfg):
	frame = bytearray(HUES[levels].tobytes())
	ox, oy = origin(cfg)
	if cfg['radarBorder']:
		for i, color in enumerate(frame):
			x, y = ox + i%20, oy + i//20
			if color == OFF and 0 <= x < 96 and 0 <= y < 48 and BORDER[y][x] == '#':
				frame[i] = 160
	frame[210] = WHITE
	return bytes(frame)


def accumulate(blob, cfg, levels, tile=None):
	"""Take the strongest echo per LED; detect nearby rain at source resolution."""
	with Image.open(BytesIO(blob)) as image:
		if image.width * image.height > 4_000_000:
			raise ValueError('Unexpected radar dimensions')
		rgba = np.asarray(image.convert('RGBA'))
	h, w = rgba.shape[:2]
	if tile is None:
		lon = np.linspace(11.267, 20.770, w)
		my = np.linspace(merc(52.167), merc(48.047), h)
		valid = (rgba[:,:,3] >= 250) & (lon <= 19.624) & (my[:,None] <= merc(51.458))
		palette = np.asarray(RGB, dtype='int32')
	else:
		tx, ty = tile
		lon = (tx + (np.arange(w)+.5)/w) * 360/64 - 180
		my = math.pi * (1 - 2*(ty + (np.arange(h)+.5)/h)/64)
		valid = rgba[:,:,3] > 0
		palette = np.array([list(color[:3]) for color in RV], dtype='int32')
	y, x = np.nonzero(valid & np.any(rgba[:,:,:3], axis=2))
	if not len(x):
		return math.inf, 0
	# Classify distinct RGB values once, rather than comparing each pixel to the scale.
	rgb = rgba[y,x,:3].astype('uint32')
	colors, indices = np.unique((rgb[:,0]<<16) | (rgb[:,1]<<8) | rgb[:,2], return_inverse=True)
	lut = np.zeros(len(colors), dtype='uint8')
	for i, color in enumerate(colors):
		diffs = palette - [int(color)>>16, (int(color)>>8)&255, int(color)&255]
		dist = np.sum(diffs*diffs, axis=1)
		j = int(dist.argmin())
		if dist[j] <= 3 * 24**2:
			lut[i] = j+1 if tile is None else min(15, (4+j)//4)
	values = lut[indices.reshape(-1)]
	ox, oy = origin(cfg)
	xx = np.floor(1 + SCALE*(np.radians(lon[x])-WEST)).astype(int) - ox
	yy = np.floor(1 + SCALE*(NORTH-my[y])).astype(int) - oy
	inside = (xx>=0) & (xx<20) & (yy>=0) & (yy<20)
	np.maximum.at(levels, (yy[inside], xx[inside]), values[inside])
	lat = np.degrees(np.arctan(np.sinh(my[y])))
	distance = 111.32*np.hypot(lat-cfg['lat'], (lon[x]-cfg['lon'])*math.cos(math.radians(cfg['lat'])))
	wet = (values*4 >= cfg['rainDbz']) & (distance <= cfg['rainRadius'])
	return (float(distance[wet].min()), int(values[wet].max())*4) if wet.any() else (math.inf, 0)


async def fetch(session, cfg):
	levels = np.zeros((20,20), dtype='uint8')
	if cfg['radarSrc'] != 2:
		base = CHMU + ('png_masked/' if cfg['radarSrc'] else 'png/')
		async with session.get(base) as response:
			listing = await response.text()
		files = re.findall(r'pacz2gmaps3\.z_max3d\.(\d{8})\.(\d{4})([.\w-]*\.png)', listing)
		if not files:
			raise ValueError('No ČHMÚ frames in directory index')
		day, hhmm, suffix = max(files)
		async with session.get(f'{base}pacz2gmaps3.z_max3d.{day}.{hhmm}{suffix}') as response:
			nearest, maximum = await asyncio.to_thread(accumulate, await response.read(), cfg, levels)
		stamp = f'{hhmm[:2]}:{hhmm[2:]} UTC'
	else:
		async with session.get('https://api.rainviewer.com/public/weather-maps.json') as response:
			index = await response.json()
		latest = index['radar']['past'][-1]
		base = index['host'] + latest['path']
		stamp = datetime.fromtimestamp(latest['time'], timezone.utc).strftime('%H:%M UTC')
		nearest, maximum = math.inf, 0
		# The 96×48 map starts one LED west/north of its projection anchor.
		# Zoom 6 spans the globe with 64 tiles along each axis.
		west = WEST - 1 / SCALE
		east = west + 96 / SCALE
		north = NORTH + 1 / SCALE
		south = north - 48 / SCALE
		x_tiles = range(math.floor((1 + west/math.pi)*32), math.floor((1 + east/math.pi)*32) + 1)
		y_tiles = range(math.floor((1 - north/math.pi)*32), math.floor((1 - south/math.pi)*32) + 1)
		for ty in y_tiles:
			for tx in x_tiles:
				async with session.get(f'{base}/256/6/{tx}/{ty}/2/0_0.png') as response:
					d, mx = await asyncio.to_thread(accumulate, await response.read(), cfg, levels, (tx,ty))
				nearest, maximum = min(nearest,d), max(maximum,mx)
	return {'levels': levels, 'frames': 1, 'src': cfg['radarSrc'], 'newest': stamp, 'nearby': maximum > 0,
	        'nearestKm': round(nearest) if maximum else 0, 'maxDbz': maximum}
