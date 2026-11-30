import asyncio
from datetime import datetime
from io import BytesIO
import math
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp.test_utils import TestClient, TestServer
import numpy as np
from PIL import Image

from display import Display, Link
from editor import create_app
from feeds import select_aircraft
import radar
from screens import ART, BLANK, WHITE, builtin, mount
from settings import DEFAULTS, Settings
from station import Station


class StationTest(unittest.TestCase):
	def setUp(self):
		db = sqlite3.connect(':memory:')
		self.addCleanup(db.close)
		self.cfg = Settings(db)
		self.station = Station(self.cfg, Display(self.cfg), lambda i: builtin(i, 'cs', datetime(2026,12,1)), lambda: list(range(15)))

	def test_auto_and_rotation(self):
		s = self.station
		t = s.idle_since
		self.assertEqual(s.choose(t, {}, {}, {}), 'clock')
		self.assertEqual(s.choose(t+51, {}, {'temp': 0}, {}), 'forecast')
		self.assertEqual(s.choose(t, {}, {}, {'nearby': True}), 'radar')
		self.assertEqual(s.choose(t, {'track': 0}, {}, {'nearby': True}), 'aircraft')
		self.cfg.save(dict(mode='ROTATE', rotClock=False, rotMotif=True))
		self.assertEqual(s.choose(t, {}, {}, {}), 'motif')
		s.night = True
		self.assertEqual(s.choose(t, {}, {}, {}), 'clock')
		self.cfg.save({'nightAction': 1})
		self.assertEqual(s.choose(t, {}, {}, {}), 'off (night)')

	def test_solar_and_midnight(self):
		s = self.station
		for mode in (1, 2):
			self.cfg.save({'nightMode': mode})
			self.assertTrue(s.is_night(datetime(2026,12,1,1,tzinfo=s.tz)))
			self.assertFalse(s.is_night(datetime(2026,12,1,12,tzinfo=s.tz)))

	def test_view_priority_and_mounted_pixels(self):
		c = dict(DEFAULTS, lat=50., lon=14., planeRadius=1, viewOn=True, viewDir=0, viewRange=5)
		planes = [dict(lat=50,lon=14.01,alt_baro=1000,hex='near'), dict(lat=50.02,lon=14,alt_baro=2000,hex='view'),
		          dict(lat=50,lon=14,alt_baro='ground')]
		best = select_aircraft(planes, c)
		self.assertEqual((best['hex'],best['count'],best['altM']), ('view',2,610))
		frame = bytearray(BLANK)
		frame[1] = 90
		self.assertEqual(mount(bytes(frame),90,False,False).index(90), 39)
		self.assertEqual(mount(bytes(frame),90,True,False).index(90), 20)

	def test_masked_radar_geometry(self):
		c = dict(DEFAULTS, rainRadius=10)
		image = Image.new('RGBA',(400,300))
		x = round((c['lon']-11.267)/(20.770-11.267)*399)
		y = round((radar.merc(52.167)-radar.merc(c['lat']))/(radar.merc(52.167)-radar.merc(48.047))*299)
		for alpha, expected in [(128,0),(255,52)]:
			image.putpixel((x,y), (*radar.RGB[12],alpha))
			blob = BytesIO()
			image.save(blob,format='PNG')
			levels = np.zeros((20,20),dtype='uint8')
			nearest, maximum = radar.accumulate(blob.getvalue(),c,levels)
			self.assertEqual(maximum, expected)
			self.assertEqual(levels.max()*4, expected)
			self.assertEqual(math.isfinite(nearest), alpha == 255)
			self.assertEqual(radar.render(levels,c)[210], WHITE)


class ApplicationTest(unittest.IsolatedAsyncioTestCase):
	async def test_old_database_then_export_import_and_restart(self):
		with tempfile.TemporaryDirectory() as directory:
			path = Path(directory)/'old.db'
			db = sqlite3.connect(path)
			with db:
				db.execute('CREATE TABLE motifs (id INTEGER PRIMARY KEY, name TEXT, px BLOB)')
				db.execute('INSERT INTO motifs VALUES(100, ?, ?)', ('Old motif', bytes([120])*400))
			db.close()
			with patch('feeds.Feed.run', new=AsyncMock()), patch('display.Display.run', new=AsyncMock()):
				async with TestClient(TestServer(create_app(None,path))) as client:
					async def post(url, data):
						res = await client.post('/api/'+url,json=data)
						self.assertEqual(res.status,200)
						return await res.json()
					res = await client.get('/api/motifs')
					listing = await res.json()
					self.assertEqual(len(listing['builtin']), len(ART)+1)
					self.assertEqual(listing['user'][0]['name'], 'Old motif')
					await post('motif/show', {'id':100})
					await post('config', {'brightDay':37, 'lang':'en'})
					backup = await (await client.get('/api/export')).json()
					await post('reset', {})
					await post('import', backup)
					res = await client.post('/api/config',json={'lat': 'oops', 'brightDay':1})
					self.assertEqual(res.status,400)
				async with TestClient(TestServer(create_app(None,path))) as client:
					config = await (await client.get('/api/config')).json()
					self.assertEqual((config['brightDay'],config['lang']), (37,'en'))
					s = await (await client.get('/api/status')).json()
					self.assertEqual((s['mode'],s['screen'],s['frame']), ('MOTIF','motif','78'*400))

	async def test_ble_info_and_power_ack(self):
		client = AsyncMock()
		client.services = Mock()
		client.services.get_characteristic.return_value.properties = ['write-without-response']
		link = Link(client)
		await link.start()
		notify = client.start_notify.await_args.args[1]
		async def reply(characteristic, data, response):
			self.assertEqual(data, bytes.fromhex('aa020101ae'))
			notify(None, bytes.fromhex('aa0200ff'))  # bad checksum ignored
			notify(None, bytes.fromhex('aa0200ac'))
		client.write_gatt_char.side_effect = reply
		await asyncio.wait_for(link.power(True), .5)
