"""Run the Hello Fairy display station and web dashboard on Raspberry Pi OS."""

import argparse
import asyncio
import html
import os
from pathlib import Path
import re
import sqlite3
from time import monotonic

from aiohttp import ClientSession, ClientTimeout, web

from display import Display
from screens import ART, SOURCE, builtin
from settings import DEFAULTS, Settings, timezone
from station import Station


WEB_HEADER = SOURCE / 'web_page.h'
SLOTS = range(100, 116)


def read_frame(data):
	value = data.get('px')
	if not isinstance(value, str) or not re.fullmatch(r'[0-9a-fA-F]{800}', value):
		raise web.HTTPBadRequest(text='px must be 800 hex characters')
	return bytes(254 if 180 < c < 254 else c for c in bytes.fromhex(value))


async def body(request):
	try:
		data = await request.json()
	except ValueError:
		raise web.HTTPBadRequest(text='Invalid JSON') from None
	if not isinstance(data, dict):
		raise web.HTTPBadRequest(text='Expected a JSON object')
	return data


def create_app(address, db_path):
	header = WEB_HEADER.read_text(encoding='utf-8')
	match = re.search(r'WEB_PAGE\[\] PROGMEM = R"HTML\((.*?)\)HTML";', header, re.S)
	if not match:
		raise RuntimeError(f'Cannot extract WEB_PAGE from {WEB_HEADER}')
	# Network provisioning and OS updates belong to Linux. Keep these changes
	# at the Pi boundary, never in the Arduino header or a copied dashboard.
	page = match[1].replace('ESP32 Fairy Curtain', 'Fairy Curtain · Raspberry Pi').replace("['wifi','WiFi'],", '')
	page = page.replace("tab(location.hash.slice(1)||'stav')", "tab(TABS.some(([id])=>id==location.hash.slice(1))?location.hash.slice(1):'stav')")
	page = page.replace('</style>', '''#s-system .card:has(#fw), #s-system button[onclick*="/api/reboot"],
	.row:has([data-k=hostname]) {display:none}</style>''')
	page = page.replace('Smazat všechna nastavení včetně WiFi?', 'Obnovit nastavení aplikace?').replace('Delete all settings including WiFi?', 'Reset application settings?')
	page = page.replace("${L('volné, největší blok','free, largest block')} ${Math.round(s.heapMax/1024)} kB", "${L('volné','free')}")
	routes = web.RouteTableDef()

	db = sqlite3.connect(db_path)
	db.row_factory = sqlite3.Row
	db.execute('CREATE TABLE IF NOT EXISTS motifs (id INTEGER PRIMARY KEY, name TEXT, px BLOB)')
	cfg = Settings(db)
	if address:
		cfg.save({'fairyMac': address})
	display = Display(cfg)
	builtin_ids = range(len(ART)+1)

	def motif(motif_id):
		if type(motif_id) is int and motif_id in builtin_ids:
			return builtin(motif_id, cfg['lang'], station.local())
		if type(motif_id) is not int or motif_id not in SLOTS:
			raise web.HTTPNotFound(text='unknown motif')
		row = db.execute('SELECT * FROM motifs WHERE id = ?', (motif_id,)).fetchone()
		if row is None:
			raise web.HTTPNotFound(text='unknown motif')
		return row

	def ids():
		return [*builtin_ids, *(row['id'] for row in db.execute('SELECT id FROM motifs ORDER BY id'))]

	station = Station(cfg, display, motif, ids)

	def configure(data):
		old = dict(cfg)
		try:
			cfg.save(data)
		except (ValueError, TypeError, OverflowError) as exc:
			raise web.HTTPBadRequest(text=str(exc)) from None
		if old['fairyMac'] != cfg['fairyMac'] or old['fairyOn'] != cfg['fairyOn']:
			display.reconnect()
		station.tz = timezone(cfg['tz'])
		if old['mode'] != cfg['mode']:
			station.rot_since = station.idle_since = monotonic()
		if old['motifId'] != cfg['motifId']:
			station.active = cfg['motifId']
		station.tick()
		display.changed.set()

	@routes.get('/')
	async def index(request):
		return web.Response(text=page, content_type='text/html')

	@routes.get('/api/config')
	async def config(request):
		return web.json_response(cfg)

	@routes.post('/api/config')
	@routes.post('/api/import')
	async def save_config(request):
		data = await body(request)
		configure(data.get('settings', data))
		return web.json_response(cfg)

	@routes.get('/api/export')
	async def export_config(request):
		return web.json_response({'device': 'Raspberry Pi Fairy Curtain', 'settings': cfg},
		                         headers={'Content-Disposition': 'attachment; filename="fairy-curtain.json"'})

	@routes.post('/api/reset')
	async def reset(request):
		configure(DEFAULTS)
		display.restore()
		return web.json_response({'ok': True})

	@routes.post('/api/mode')
	async def mode(request):
		configure({'mode': (await body(request)).get('mode')})
		display.restore()
		return web.json_response({'ok': True})

	@routes.post('/api/curtain/test')
	async def test_picture(request):
		station.test_until = monotonic()+15
		station.tick()
		display.restore()
		return web.json_response({'ok': True})

	@routes.post('/api/curtain/reconnect')
	@routes.post('/api/curtain/forget')
	async def reconnect(request):
		if request.path.endswith('/forget'):
			cfg.save({'fairyMac': ''})
		display.reconnect()
		return web.json_response({'ok': True})

	@routes.get('/api/status')
	async def status(request):
		now = station.local()
		plane, weather, rain = station.data
		sock = request.transport.get_extra_info('sockname')
		curtain = {k: html.escape(v) if isinstance(v,str) else v for k,v in display.status.items()}
		for key, timestamp in [('connectedS',display.connected_at), ('lastUploadAgo',display.last_upload), ('errorAgo',display.error_at)]:
			if timestamp:
				curtain[key] = int(monotonic()-timestamp)
		curtain.setdefault('bright', display.bright)
		curtain.setdefault('power', display.on)
		return web.json_response(dict(time=now.strftime('%H:%M:%S'), date=now.strftime('%d.%m.%Y'), fw='Raspberry Pi',
			wifi=dict(connected=True, ip=sock[0]), uptime=int(monotonic()-station.started),
			heap=os.sysconf('SC_AVPHYS_PAGES')*os.sysconf('SC_PAGE_SIZE'), mode=cfg['mode'], night=station.night,
			screen='editor' if display.preview else station.screen, frame=display.frame.hex(), curtain=curtain,
			plane=dict(plane, on=cfg['planeOn']), forecast=dict(weather, on=cfg['fcOn']),
			radar=dict({k:v for k,v in rain.items() if k != 'levels'}, on=cfg['radarOn'])))

	@routes.get('/api/motifs')
	async def listing(request):
		rows = db.execute('SELECT id, name FROM motifs ORDER BY id')
		library = [{'id': i, 'name': motif(i)['name']} for i in builtin_ids]
		return web.json_response({'builtin': library, 'user': list(map(dict, rows)), 'userMax': len(SLOTS),
		                          'active': station.active, 'chosen': cfg['motifId'], 'cycle': cfg['motifCycle']})

	@routes.get('/api/motif')
	async def get(request):
		try:
			row = motif(int(request.query.get('id', '')))
		except ValueError:
			raise web.HTTPBadRequest(text='Expected integer id') from None
		return web.json_response({'id': row['id'], 'name': row['name'], 'px': row['px'].hex(), 'user': row['id'] in SLOTS})

	@routes.post('/api/motif/save')
	async def save(request):
		data = await body(request)
		frame = read_frame(data)
		name = data.get('name')
		if not isinstance(name, str) or not name.strip():
			raise web.HTTPBadRequest(text='Expected motif name')
		name = name.strip().encode('utf-8')[:23].decode('utf-8', errors='ignore')
		with db:
			if 'id' in data:
				key = motif(data['id'])['id']
				if key not in SLOTS:
					raise web.HTTPBadRequest(text='Read-only motif')
				db.execute('UPDATE motifs SET name=?, px=? WHERE id=?', (name, frame, key))
			else:
				used = {row['id'] for row in db.execute('SELECT id FROM motifs')}
				key = next((i for i in SLOTS if i not in used), None)
				if key is None:
					raise web.HTTPBadRequest(text='full')
				db.execute('INSERT INTO motifs VALUES (?, ?, ?)', (key, name, frame))
		station.tick()
		return web.json_response({'ok': True, 'id': key})

	@routes.post('/api/motif/delete')
	async def delete(request):
		key = motif((await body(request)).get('id'))['id']
		if key not in SLOTS:
			raise web.HTTPBadRequest(text='Read-only motif')
		with db:
			db.execute('DELETE FROM motifs WHERE id=?', (key,))
			if cfg['motifId'] == key:
				cfg.save({'motifId': 0})
		station.tick()
		return web.json_response({'ok': True})

	@routes.post('/api/motif/show')
	async def show(request):
		row = motif((await body(request)).get('id'))
		configure(dict(mode='MOTIF', motifId=row['id'], motifCycle=False))
		display.restore()
		return web.json_response({'ok': True})

	@routes.post('/api/motif/preview')
	async def preview(request):
		display.set_frame(read_frame(await body(request)), preview=True)
		return web.json_response({'ok': True})

	async def lifecycle(app):
		async with ClientSession(timeout=ClientTimeout(total=25), raise_for_status=True,
		                         headers={'User-Agent':'Fairy-Curtain-Pi/1.0'}) as session:
			jobs = [station.run(), display.run(), station.plane.run(session,cfg,'planePeriod'),
			        station.weather.run(session,cfg,900), station.radar.run(session,cfg,300)]
			tasks = [asyncio.create_task(job) for job in jobs]
			try:
				yield
			finally:
				for task in tasks:
					task.cancel()
				await asyncio.gather(*tasks, return_exceptions=True)
				db.close()

	app = web.Application(client_max_size=8192)
	app.add_routes(routes)
	app.cleanup_ctx.append(lifecycle)
	return app


if __name__ == '__main__':
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument('--address', help='Bluetooth address (default: discover by name)')
	parser.add_argument('--host', default='0.0.0.0')
	parser.add_argument('--port', type=int, default=8080)
	parser.add_argument('--db', default=Path.home() / 'fairy-motifs.sqlite3', help='SQLite file for custom motifs')
	args = parser.parse_args()
	web.run_app(create_app(args.address, args.db), host=args.host, port=args.port)
