"""Screen selection, data freshness and local display policy."""

import asyncio
from datetime import datetime
from time import monotonic

from astral import Observer
from astral.sun import elevation
import numpy as np

import feeds
import radar
import screens
from settings import timezone


class Station:
	def __init__(self, cfg, display, motif, ids):
		self.cfg, self.display = cfg, display
		self.motif, self.ids = motif, ids
		self.active = cfg['motifId']
		self.started = self.since = self.rot_since = self.idle_since = self.motif_since = monotonic()
		self.plane_since = self.last_seen = 0
		self.last_plane = {}
		self.screen = 'clock'
		self.night = False
		self.rotation = 0
		self.plane = feeds.Feed(feeds.aircraft, ('planePeriod','planeRadius','planeMinAlt','planeCallsign','viewOn','viewDir','viewHalf','viewRange'), 'planeOn')
		self.weather = feeds.Feed(feeds.forecast, (), 'fcOn')
		self.radar = feeds.Feed(radar.fetch, ('rainRadius','rainDbz','radarSrc'), 'radarOn')
		self.data = ({}, {}, {})
		self.tz = timezone(cfg['tz'])
		self.test_until = 0

	def local(self):
		return datetime.now(self.tz)

	def is_night(self, local):
		c = self.cfg
		if c['nightMode'] == 2:
			return elevation(Observer(c['lat'], c['lon']), local, with_refraction=False) < -0.833
		if c['nightMode'] == 1:
			start, end = c['nightStart'], c['nightEnd']
			now = local.strftime('%H:%M')
			return start <= now < end if start <= end else now >= start or now < end
		return False

	def choose(self, tick, plane, weather, rain):
		c = self.cfg
		if tick < self.test_until:
			return 'test'
		if self.night and c['nightAction']:
			return 'off (night)'
		fixed = {'CLOCK':'clock', 'RADAR':'radar', 'FORECAST':'forecast', 'PLANE':'aircraft', 'MOTIF':'motif'}
		if c['mode'] in fixed:
			return fixed[c['mode']]
		if self.night and c['nightClockOnly']:
			return 'clock'
		wet = rain.get('nearby')
		if c['mode'] == 'ROTATE':
			choices = [('clock', c['rotClock']), ('forecast', c['rotForecast'] and weather),
			           ('radar', c['rotRadar'] and rain and (wet or c['rotRadarDry'])),
			           ('aircraft', c['rotPlane'] and plane), ('motif', c['rotMotif'])]
			if tick-self.rot_since >= c['rotS'] or not choices[self.rotation][1]:
				for step in range(1,6):
					i = (self.rotation+step)%5
					if choices[i][1]:
						self.rotation, self.rot_since = i, tick
						break
				else:
					return 'clock'
			return choices[self.rotation][0]
		if plane and c['autoPlane'] == 0:
			return 'aircraft'
		if plane and c['autoPlane'] == 1 and (tick-self.plane_since)%(c['autoPlaneShow']+c['autoPlaneEvery']) < c['autoPlaneShow']:
			return 'aircraft'
		if self.screen == 'aircraft' and c['autoPlane'] == 0 and c['planeOn'] and tick-self.since < c['planeMinShow']:
			return 'aircraft'
		if wet:
			return 'radar'
		if self.screen not in ('clock','forecast'):
			self.idle_since = tick
		if weather and (tick-self.idle_since)%(c['fcEvery']+c['fcShow']) >= c['fcEvery']:
			return 'forecast'
		return 'clock'

	def tick(self):
		c, display = self.cfg, self.display
		tick, local = monotonic(), self.local()
		plane = self.plane.current(c, 3*c['planePeriod'])
		weather = self.weather.current(c, 10800)
		rain = self.radar.current(c, 1800)
		if plane:
			if not self.data[0]:
				self.plane_since = tick
			self.last_seen, self.last_plane = tick, plane
		elif tick-self.last_seen > c['planeMinShow'] or not c['planeOn']:
			self.last_plane = {}
		self.data = plane, weather, rain
		self.night = self.is_night(local)
		screen = self.choose(tick, plane, weather, rain)
		if screen != self.screen:
			self.since = tick
			if screen == 'motif':
				self.motif_since = tick
		self.screen = screen
		if screen == 'clock':
			frame = screens.clock(local, c)
		elif screen == 'forecast':
			frame = screens.forecast(weather)
		elif screen == 'radar':
			frame = radar.render(rain.get('levels', np.zeros((20,20), dtype='uint8')), c)
		elif screen == 'aircraft':
			frame = screens.aircraft(self.last_plane, c)
		elif screen == 'motif':
			ids = self.ids()
			if not c['motifCycle'] or self.active not in ids:
				self.active = c['motifId'] if c['motifId'] in ids else 0
			elif tick-self.motif_since >= c['motifCycleS']:
				self.active = ids[(ids.index(self.active)+1)%len(ids)]
				self.motif_since = tick
			frame = self.motif(self.active)['px']
		elif screen == 'test':
			frame = screens.TEST
		else:
			frame = screens.BLANK
		display.bright = c['brightNight'] if self.night else c['brightDay']
		display.on = screen != 'off (night)'
		if display.selected != frame:
			display.selected = frame
			if not display.preview:
				display.restore()

	async def run(self):
		while True:
			self.tick()
			await asyncio.sleep(.5)
