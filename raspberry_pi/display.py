"""One BLE owner: coalesce frames, verify power and keep-alives, replay on reconnect."""

import asyncio
import logging
from time import monotonic

from curtain import command_characteristic, connect, packet, upload
from screens import BLANK, mount

MIN_FRAME_GAP = 1  # seconds after a completed image, as in config.h

class Link:
	def __init__(self, client):
		self.client = client
		self.cmd, self.response = command_characteristic(client)
		self.replies = asyncio.Queue(maxsize=32)

	async def start(self):
		def notified(_, data):
			if len(data) >= 4 and data[0] == 0xaa and data[2] == len(data)-4 and sum(data[:-1])%256 == data[-1]:
				if self.replies.full():
					self.replies.get_nowait()
				self.replies.put_nowait((data[1], bytes(data[3:-1])))
		await self.client.start_notify('49535343-1e4d-4bd9-ba61-23c647249616', notified)

	async def request(self, cmd, payload=b''):
		while not self.replies.empty():
			self.replies.get_nowait()
		await self.client.write_gatt_char(self.cmd, packet(cmd, payload), response=self.response)
		async def reply():
			while True:
				command, data = await self.replies.get()
				if command != cmd:
					continue
				if cmd == 0 and len(data) >= 27:
					return data  # device info
				if cmd == 1 and len(data) >= 5 and data[3] in (0, 1):
					return data  # status (some controllers also send an empty ACK)
				if cmd == 2 and not data:
					return data  # power ACK
		return await asyncio.wait_for(reply(), 3)

	async def power(self, on):
		try:
			await self.request(2, bytes([on]))
		except asyncio.TimeoutError:
			status = await self.request(1)
			if status[3] != on:
				raise RuntimeError('noAck')


class Display:
	def __init__(self, cfg):
		self.cfg = cfg
		self.changed = asyncio.Event()
		self.selected = self.frame = BLANK
		self.bright = cfg['brightDay']
		self.on = True
		self.preview = False
		self.timer = None
		self.revision = 0
		self.connecting = None
		self.last_upload = self.connected_at = self.error_at = 0
		self.status = dict(state='idle', error=None, uploads=0, uploadFails=0, seen=[])

	def set_frame(self, frame, *, preview=False, seconds=60):
		if self.timer:
			self.timer.cancel()
		self.frame, self.preview = frame, preview
		self.timer = None
		self.preview_seconds = seconds
		self.changed.set()

	def restore(self):
		self.set_frame(self.selected)

	def reconnect(self):
		self.revision += 1
		if self.connecting is not None:
			self.connecting.cancel()
		self.changed.set()

	async def session(self, client, revision):
		link = Link(client)
		await link.start()
		if revision != self.revision:
			return
		if not self.cfg['fairyMac']:
			self.cfg.save({'fairyMac': client.address})
		seen = next((d for d in self.status['seen'] if d['addr'] == client.address), {})
		self.status.update(addr=client.address, name=seen.get('name') or 'Hello Fairy', rssi=seen.get('rssi', '–'))
		self.connected_at = monotonic()
		try:
			info = await link.request(0)
			if len(info) >= 27:
				self.status.update(fw=info[:5].decode('ascii','replace'), model=info[5:20].split(b'\0')[0].decode('ascii','replace'),
				                   leds=int.from_bytes(info[20:22],'big'), cols=info[22], rows=info[24],
				                   mismatch=(int.from_bytes(info[20:22],'big'), info[22], info[24], info[26]) != (400,20,20,3))
		except asyncio.TimeoutError:
			pass
		shown = power = brightness = None
		last_upload, ping, misses = 0, monotonic(), 0
		while self.cfg['fairyOn'] and self.revision == revision:
			if not client.is_connected:
				raise RuntimeError('disconnected')
			self.changed.clear()
			on = self.on or self.preview
			if power != on:
				await link.power(on)
				power, shown = on, None
			frame = mount(self.frame, self.cfg['fairyRot'], self.cfg['fairyFlipH'], self.cfg['fairyFlipV'])
			level = self.bright
			refresh = self.cfg['fairyRefresh'] * 60
			if on and (shown != frame or (refresh and monotonic()-last_upload >= refresh)):
				remaining = last_upload + MIN_FRAME_GAP - monotonic()
				if remaining > 0:
					await asyncio.sleep(remaining)
					continue  # pick up the newest version after the pause
				self.status.update(state='sending')
				start = monotonic()
				await upload(client, frame, level)
				last_upload = monotonic()
				self.status['uploads'] += 1
				self.last_upload = last_upload
				self.status['mtu'] = link.cmd.max_write_without_response_size + 3
				self.status['lastUploadMs'] = round((last_upload-start)*1000)
				shown, brightness = frame, level
			elif on and level != brightness:
				await client.write_gatt_char(link.cmd, packet(0xd0, bytes((0,level,100,1))), response=link.response)
				brightness = level
			self.status.update(state='ready', error=None, power=power, bright=level)
			if self.preview and not self.timer and not self.changed.is_set():
				self.timer = asyncio.get_running_loop().call_later(self.preview_seconds, self.restore)
			if monotonic()-ping >= 20:
				try:
					await link.request(1)
					misses = 0
				except asyncio.TimeoutError:
					misses += 1
					if misses >= 3:
						raise RuntimeError('ping')
				ping = monotonic()
			try:
				await asyncio.wait_for(self.changed.wait(), 1)
			except asyncio.TimeoutError:
				pass

	async def run(self):
		backoff = 2
		try:
			while True:
				if not self.cfg['fairyOn']:
					self.status.update(state='disabled')
					self.changed.clear()
					await self.changed.wait()
					continue
				client = None
				revision = self.revision
				uploads_before = self.status['uploads']
				try:
					self.status.update(state='connecting')
					self.connecting = asyncio.create_task(connect(self.cfg['fairyMac'], seen=self.status['seen']))
					try:
						client = await self.connecting
					except asyncio.CancelledError:
						if asyncio.current_task().cancelling():
							raise
						continue  # Address changed or control disabled during discovery.
					finally:
						self.connecting = None
					if revision != self.revision or not self.cfg['fairyOn']:
						continue
					await self.session(client, revision)
					backoff = 2
				except Exception as exc:
					logging.warning('Bluetooth: %s', exc)
					if self.status['uploads'] > uploads_before or self.status['state'] == 'ready':
						backoff = 2
					if self.status['state'] == 'sending':
						self.status['uploadFails'] += 1
					self.status.update(state='backoff', error=str(exc) or type(exc).__name__)
					self.error_at = monotonic()
				finally:
					if client:
						self.connected_at = 0
						try:
							await client.disconnect()
						except Exception as exc:
							logging.warning('Disconnect: %s', exc)
				if self.status['state'] == 'backoff':
					for _ in range(backoff):
						if revision != self.revision:
							break
						await asyncio.sleep(1)
					backoff = min(60, backoff*2)
		finally:
			if self.timer:
				self.timer.cancel()
