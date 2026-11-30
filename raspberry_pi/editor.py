"""Serve the shared motif editor on Raspberry Pi OS."""

import argparse
import asyncio
from contextlib import suppress
import logging
from pathlib import Path
import re
import sqlite3

from aiohttp import web

from curtain import SIZE, connect, upload


WEB_HEADER = Path(__file__).resolve().parents[1] / 'ESP32_Fairy_Curtain' / 'web_page.h'
SLOTS = range(100, 116)
BLANK = bytes([254]) * (SIZE * SIZE)


class Display:
	"""Finish the current upload, then send only the most recent request."""

	def __init__(self, address):
		self.address = address
		self.changed = asyncio.Event()
		self.selected = BLANK
		self.frame = BLANK
		self.preview = False
		self.timer = None
		self.status = {'state': 'idle', 'error': None}

	def set_frame(self, frame, *, preview=False):
		if self.timer:
			self.timer.cancel()
			self.timer = None
		self.frame = frame
		self.preview = preview
		self.changed.set()

	def restore(self):
		self.set_frame(self.selected)

	async def run(self):
		client = None
		try:
			while True:
				await self.changed.wait()
				self.changed.clear()
				try:
					if client is None or not client.is_connected:
						self.status = {'state': 'connecting', 'error': None}
						client = await connect(self.address)
						self.address = client.address
					self.status = {'state': 'sending', 'error': None}
					self.changed.clear()  # Include edits made during discovery.
					await upload(client, self.frame)
					self.status = {'state': 'ready', 'error': None}
					if self.preview and not self.changed.is_set():
						self.timer = asyncio.get_running_loop().call_later(60, self.restore)
				except Exception as exc:
					logging.exception('Curtain upload failed')
					self.status = {'state': 'idle', 'error': str(exc) or type(exc).__name__}
					if client is not None:
						try:
							await client.disconnect()
						except Exception:
							logging.exception('Failed to release BLE connection')
						client = None
		finally:
			if self.timer:
				self.timer.cancel()
			if client is not None:
				await client.disconnect()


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
	# Use the firmware's editor and replace only its full-dashboard startup.
	startup = "tab(location.hash.slice(1)||'stav');load().then(status);setInterval(status,2000);"
	if match[1].count(startup) != 1:
		raise RuntimeError('Shared page startup changed; check the Pi editor integration')
	page = match[1].replace(startup, """
		document.title = $('h1').textContent = 'Fairy Curtain · Raspberry Pi';
		tab('motivy');
		for (const el of [$('#nav'), $('#savebar'), $('#mlib').closest('.card'),
		                  $('[data-k=motifCycle]').closest('.card')]) { el.style.display = 'none'; }
		status = async function () {
			try {
				const {curtain} = await api('/api/status');
				$('#sub').textContent = curtain.error || L(...CST[curtain.state]);
			} catch (error) { $('#sub').textContent = error.message; }
		};
		status(); setInterval(status, 2000);
	""")
	display = Display(address)
	routes = web.RouteTableDef()

	db = sqlite3.connect(db_path)
	db.row_factory = sqlite3.Row
	db.execute('CREATE TABLE IF NOT EXISTS motifs (id INTEGER PRIMARY KEY, name TEXT, px BLOB)')
	chosen = None

	def motif(motif_id):
		if type(motif_id) is not int or motif_id not in SLOTS:
			raise web.HTTPNotFound(text='unknown motif')
		row = db.execute('SELECT * FROM motifs WHERE id = ?', (motif_id,)).fetchone()
		if row is None:
			raise web.HTTPNotFound(text='unknown motif')
		return row

	@routes.get('/')
	async def index(request):
		return web.Response(text=page, content_type='text/html')

	@routes.get('/api/config')
	async def config(request):
		return web.json_response({'editorOnly': True, 'lang': 'cs'})

	@routes.get('/api/status')
	async def status(request):
		return web.json_response({'curtain': display.status})

	@routes.get('/api/motifs')
	async def listing(request):
		rows = db.execute('SELECT id, name FROM motifs ORDER BY id')
		return web.json_response({'builtin': [], 'user': list(map(dict, rows)), 'userMax': len(SLOTS),
		                          'chosen': chosen, 'cycle': False})

	@routes.get('/api/motif')
	async def get(request):
		try:
			row = motif(int(request.query.get('id', '')))
		except ValueError:
			raise web.HTTPBadRequest(text='Expected integer id') from None
		return web.json_response({'id': row['id'], 'name': row['name'], 'px': row['px'].hex(), 'user': True})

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
				db.execute('UPDATE motifs SET name=?, px=? WHERE id=?', (name, frame, key))
			else:
				used = {row['id'] for row in db.execute('SELECT id FROM motifs')}
				key = next((i for i in SLOTS if i not in used), None)
				if key is None:
					raise web.HTTPBadRequest(text='full')
				db.execute('INSERT INTO motifs VALUES (?, ?, ?)', (key, name, frame))
		if key == chosen:
			display.selected = frame
			if not display.preview:
				display.restore()
		return web.json_response({'ok': True, 'id': key})

	@routes.post('/api/motif/delete')
	async def delete(request):
		nonlocal chosen
		key = motif((await body(request)).get('id'))['id']
		with db:
			db.execute('DELETE FROM motifs WHERE id=?', (key,))
		if chosen == key:
			chosen = None
			display.selected = BLANK
			if not display.preview:
				display.restore()
		return web.json_response({'ok': True})

	@routes.post('/api/motif/show')
	async def show(request):
		nonlocal chosen
		row = motif((await body(request)).get('id'))
		chosen = row['id']
		display.selected = row['px']
		display.restore()
		return web.json_response({'ok': True})

	@routes.post('/api/motif/preview')
	async def preview(request):
		display.set_frame(read_frame(await body(request)), preview=True)
		return web.json_response({'ok': True})

	async def lifecycle(app):
		worker = asyncio.create_task(display.run())
		try:
			yield
		finally:
			worker.cancel()
			with suppress(asyncio.CancelledError):
				await worker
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
