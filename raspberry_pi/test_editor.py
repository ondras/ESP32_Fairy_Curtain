import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp.test_utils import TestClient, TestServer

from curtain import picture_packets
from display import Display
from editor import create_app
from screens import BLANK
from settings import DEFAULTS


class ProtocolTest(unittest.TestCase):
	def test_asymmetric_frame(self):
		frame = bytearray(BLANK)
		frame[1] = 0       # Top row, second string: device index 20.
		frame[380] = 120   # Bottom row, first string: device index 19.
		expected = []
		start = 0
		for count in (79, 79, 79, 79, 79, 5):
			data = bytearray([0xaa, 0xda, 1 + 3 * count, 1])
			for i in range(start, start + count):
				data.extend(i.to_bytes(2, 'big'))
				data.append({19: 120, 20: 0}.get(i, 254))
			data.append(sum(data) % 256)
			expected.append(data)
			start += count
		self.assertEqual(list(picture_packets(frame)), expected)


class EditorTest(unittest.IsolatedAsyncioTestCase):
	async def asyncSetUp(self):
		self.ble = AsyncMock(address='AA:BB:CC:DD:EE:FF', name='Hello Fairy', is_connected=True)
		self.ble.name = 'Hello Fairy'
		self.ble.services = Mock()
		self.ble.services.get_characteristic.return_value.max_write_without_response_size = 242
		self.ble.services.get_characteristic.return_value.properties = ['write-without-response']
		self.enterContext(patch('display.MIN_FRAME_GAP', 0))
		self.enterContext(patch('display.connect', new=AsyncMock(return_value=self.ble)))
		self.enterContext(patch('display.Link.start', new=AsyncMock()))
		self.enterContext(patch('display.Link.request', new=AsyncMock(return_value=b'')))
		self.enterContext(patch('feeds.Feed.run', new=AsyncMock()))

	async def test_replay_after_failed_upload(self):
		display = Display(dict(DEFAULTS, fairyMac=self.ble.address))
		pixels = bytes([15]) * 400
		display.set_frame(pixels)
		finished = asyncio.Event()
		attempts = []
		async def send(client, frame, brightness):
			attempts.append(frame)
			if len(attempts) == 1:
				raise OSError('link lost halfway through frame')
			finished.set()
		with patch('display.upload', new=send), self.assertLogs(level='WARNING'):
			task = asyncio.create_task(display.run())
			try:
				await asyncio.wait_for(finished.wait(), 4)
				self.assertEqual(attempts, [pixels, pixels])
				self.assertEqual((display.status['uploads'], display.status['uploadFails']), (1, 1))
			finally:
				task.cancel()
				with self.assertRaises(asyncio.CancelledError):
					await task

	async def test_live_edits_replace_pending_frame(self):
		display = Display(dict(DEFAULTS, fairyMac=self.ble.address))
		started = asyncio.Queue()
		resume = asyncio.Event()
		async def slow_upload(client, frame, brightness):
			await started.put(frame)
			await resume.wait()

		with patch('display.upload', new=slow_upload):
			task = asyncio.create_task(display.run())
			try:
				display.set_frame(BLANK, preview=True)
				self.assertEqual(await asyncio.wait_for(started.get(), 1), BLANK)
				display.set_frame(bytes([0]) * 400, preview=True)
				latest = bytes([120]) * 400
				display.set_frame(latest, preview=True)
				resume.set()
				self.assertEqual(await asyncio.wait_for(started.get(), 1), latest)
				self.assertIsNotNone(display.timer)
				display.restore()
				self.assertEqual(await asyncio.wait_for(started.get(), 1), BLANK)
			finally:
				task.cancel()
				with self.assertRaises(asyncio.CancelledError):
					await task

	async def test_motif_workflow(self):
		frames = asyncio.Queue()
		async def capture(client, frame, brightness):
			await frames.put(frame)

		with patch('display.upload', new=capture):
			async with TestClient(TestServer(create_app(None, ':memory:'))) as http:
				await asyncio.wait_for(frames.get(), 1)  # initial clock screen
				px = '00' + 'fe' * 398 + 'ff'
				item = {'name': 'Rohy', 'px': px}
				res = await http.post('/api/motif/save', json=item)
				key = (await res.json())['id']
				res = await http.get(f'/api/motif?id={key}')
				self.assertEqual(await res.json(), dict(item, id=key, user=True))
				for endpoint, data, expected in [('show', {'id': key}, px), ('preview', {'px': '96'*400}, '96'*400)]:
					res = await http.post('/api/motif/' + endpoint, json=data)
					self.assertEqual(res.status, 200)
					self.assertEqual(await asyncio.wait_for(frames.get(), 1), bytes.fromhex(expected))
				res = await http.post('/api/motif/preview', json={'px': 'xyz'})
				self.assertEqual(res.status, 400)
				await http.post('/api/motif/delete', json={'id': key})
				res = await http.get('/api/motifs')
				self.assertEqual((await res.json())['user'], [])
		self.ble.disconnect.assert_awaited_once()
