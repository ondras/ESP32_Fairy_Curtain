"""Persist application settings alongside existing editor motifs, without migrating them."""

import json
from datetime import datetime
import re
import socket
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.tz import tzstr


DEFAULTS = dict(hostname=socket.gethostname(), tz='CET-1CEST,M3.5.0,M10.5.0/3', lang='cs',
	lat=50.0755, lon=14.4378, place='Praha', planeOn=True, planeRadius=10, planePeriod=10,
	planeMinShow=10, planeMinAlt=0, planeCallsign=False, planeColAlt=True, planeCol=30,
	viewOn=False, viewDir=135, viewHalf=30, viewRange=5, radarOn=True, rainRadius=50, rainDbz=20,
	radarSrc=1, radarBorder=True, clockCol=255, dateCol=90, clockDate=True, fcOn=True, fcEvery=50, fcShow=15,
	rotClock=True, rotForecast=True, rotRadar=True, rotPlane=True, rotMotif=False, rotS=30, rotRadarDry=False,
	autoPlane=0, autoPlaneEvery=60, autoPlaneShow=20, brightDay=60, brightNight=15, nightMode=0,
	nightStart='22:00', nightEnd='06:00', nightAction=0, nightClockOnly=True, fairyOn=True, fairyMac='',
	fairyRot=0, fairyFlipH=False, fairyFlipV=False, fairyRefresh=15, motifId=0, motifCycle=False, motifCycleS=30,
	mode='AUTO')
MODES = ('AUTO','CLOCK','PLANE','RADAR','FORECAST','ROTATE','MOTIF')
LIMITS = dict(lat=(-85,85), lon=(-180,180), planeRadius=(1,100), planePeriod=(5,300), planeMinShow=(0,120),
	planeMinAlt=(0,15000), viewDir=(0,359), viewHalf=(5,90), viewRange=(1,50), rainRadius=(5,500), rainDbz=(4,60),
	radarSrc=(0,2), fcEvery=(5,3600), fcShow=(5,600), rotS=(10,3600), autoPlane=(0,2), autoPlaneEvery=(10,3600),
	autoPlaneShow=(5,600), brightDay=(1,100), brightNight=(1,100), nightMode=(0,2), nightAction=(0,1),
	fairyRefresh=(0,1440), motifCycleS=(10,3600), motifId=(0,115))


def timezone(name):
	try:
		return ZoneInfo(name)
	except ZoneInfoNotFoundError:
		if not re.match(r'[A-Za-z]{3,}[+-]?\d', name):
			raise ValueError(f'Unknown timezone: {name}') from None
		return tzstr(name, posix_offset=True)


def validate(data):
	if not isinstance(data, dict):
		raise ValueError('Expected settings object')
	clean = {}
	for key, value in data.items():
		if key not in DEFAULTS or key == 'hostname':
			continue
		typ = type(DEFAULTS[key])
		valid = type(value) is typ or (typ is float and type(value) is int)
		if key in LIMITS and valid:
			lo, hi = LIMITS[key]
			valid = lo <= value <= hi
		elif key in ('clockCol','dateCol','planeCol') and valid:
			valid = 0 <= value <= 180 or value == 255
		elif key in ('nightStart','nightEnd') and valid:
			valid = re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value)
		elif key == 'fairyMac' and valid:
			value = value.upper().replace('-', ':')
			valid = not value or re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', value)
		elif key == 'fairyRot':
			valid = valid and value in (0,90,180,270)
		elif key == 'place' and valid:
			valid = len(value) <= 128
		elif key == 'mode':
			valid = value in MODES
		elif key == 'lang':
			valid = value in ('cs','en')
		elif key == 'tz' and valid:
			if not value or len(value) > 128:
				raise ValueError('Invalid timezone')
			# POSIX strings may parse but still yield an impossible UTC offset.
			datetime.now(timezone(value)).utcoffset()
		if not valid:
			raise ValueError(f'Invalid setting: {key}')
		clean[key] = value
	return clean


class Settings(dict):
	def __init__(self, db):
		super().__init__(DEFAULTS)
		self.db = db
		db.execute('CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
		row = db.execute('SELECT data FROM settings WHERE id=1').fetchone()
		if row:
			self.update(validate(json.loads(row[0])))

	def save(self, data):
		values = self | validate(data)
		with self.db:
			self.db.execute('INSERT OR REPLACE INTO settings VALUES (1, ?)', (json.dumps(values),))
		self.update(values)
