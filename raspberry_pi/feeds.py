"""Independent network polls; never wait for an internet service to draw a clock."""

import asyncio
import html
import logging
from math import atan2, cos, degrees, hypot, isfinite, radians, sin
from time import monotonic


def number(value, default=None):
	try:
		result = float(value)
	except (ValueError, TypeError):
		return default
	return result if isfinite(result) else default


def select_aircraft(planes, cfg):
	candidates = []
	lat = radians(cfg['lat'])
	for p in planes:
		alt, plat, plon = (number(p.get(key)) for key in ('alt_baro','lat','lon'))
		if None in (alt, plat, plon):
			continue
		alt *= .3048
		p_lat = radians(plat)
		dlon = radians(plon - cfg['lon'])
		east = sin(dlon)*cos(p_lat)
		north = cos(lat)*sin(p_lat) - sin(lat)*cos(p_lat)*cos(dlon)
		dist = 6371*atan2(hypot(east,north), sin(lat)*sin(p_lat)+cos(lat)*cos(p_lat)*cos(dlon))
		bearing = degrees(atan2(east, north))
		view = cfg['viewOn'] and dist <= cfg['viewRange'] and abs((bearing-cfg['viewDir']+180)%360-180) <= cfg['viewHalf']
		callsign = (p.get('flight') or '').strip()
		if (not view and dist > cfg['planeRadius']) or alt < cfg['planeMinAlt'] or (cfg['planeCallsign'] and not callsign):
			continue
		# The shared dashboard builds its status table with innerHTML.
		info = {key: html.escape(str(p.get(field) or '')) for key, field in [('reg','r'),('type','t'),('hex','hex')]}
		info.update(callsign=html.escape(callsign), altM=round(alt), speedKmh=round(number(p.get('gs'), 0)*1.852),
		            distKm=dist, track=number(p.get('track'), number(p.get('true_heading'), 0)), nearby=True)
		candidates.append((not view, dist, info))
	if not candidates:
		return {}
	best = min(candidates, key=lambda item: item[:2])[2]
	return dict(best, count=len(candidates))


async def aircraft(session, cfg):
	radius = max(cfg['planeRadius'], cfg['viewRange'] if cfg['viewOn'] else 0)
	url = f"https://opendata.adsb.fi/api/v3/lat/{cfg['lat']:.5f}/lon/{cfg['lon']:.5f}/dist/{radius/1.852:.1f}"
	async with session.get(url) as response:
		return select_aircraft((await response.json())['ac'], cfg)


async def forecast(session, cfg):
	params = dict(latitude=cfg['lat'], longitude=cfg['lon'], current='temperature_2m,weather_code,is_day,wind_speed_10m',
	              daily='temperature_2m_max,temperature_2m_min', timezone='auto', wind_speed_unit='ms', forecast_days=2)
	async with session.get('https://api.open-meteo.com/v1/forecast', params=params) as response:
		data = await response.json()
	cur, day = data['current'], data['daily']
	return dict(temp=float(cur['temperature_2m']), code=int(cur['weather_code']), day=bool(cur['is_day']), wind=cur['wind_speed_10m'],
	            todayMax=round(day['temperature_2m_max'][0]), todayMin=round(day['temperature_2m_min'][0]),
	            tomorrowMax=round(day['temperature_2m_max'][1]), tomorrowMin=round(day['temperature_2m_min'][1]))


class Feed:
	def __init__(self, fetch, keys, enable):
		self.fetch = fetch
		self.keys = ('lat', 'lon', enable, *keys)
		self.enable = enable
		self.values = {}
		self.signature = None
		self.updated = 0

	def signature_for(self, cfg):
		return tuple(cfg[key] for key in self.keys)

	def current(self, cfg, max_age):
		if self.signature == self.signature_for(cfg) and monotonic()-self.updated <= max_age:
			return self.values
		return {}

	async def run(self, session, cfg, interval):
		due = 0
		while True:
			signature = self.signature_for(cfg)
			if signature != self.signature:
				self.signature, self.values, due = signature, {}, 0
			if cfg[self.enable] and monotonic() >= due:
				period = cfg[interval] if isinstance(interval, str) else interval
				try:
					self.values = await self.fetch(session, dict(cfg))
					self.updated = monotonic()
				except Exception as exc:
					logging.warning('%s: %s', self.fetch.__module__+'.'+self.fetch.__name__, exc)
					period = min(period, 60)
				due = monotonic() + period
			await asyncio.sleep(1)
