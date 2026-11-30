import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer

from curtain import picture_packets
from editor import BLANK, Display, create_app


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
	async def test_live_edits_replace_pending_frame(self):
		display = Display(None)
		started = asyncio.Queue()
		resume = asyncio.Event()
		async def slow_upload(client, frame):
			await started.put(frame)
			await resume.wait()

		ble = AsyncMock(address='test', is_connected=True)
		with patch('editor.connect', new=AsyncMock(return_value=ble)), patch('editor.upload', new=slow_upload):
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
		ble = AsyncMock(address='test', is_connected=True)
		frames = asyncio.Queue()
		async def capture(client, frame):
			await frames.put(frame)

		with patch('editor.connect', new=AsyncMock(return_value=ble)), patch('editor.upload', new=capture):
			async with TestClient(TestServer(create_app(None, ':memory:'))) as http:
				px = '00' + 'fe' * 398 + 'ff'
				item = {'name': 'Rohy', 'px': px}
				res = await http.post('/api/motif/save', json=item)
				key = (await res.json())['id']
				res = await http.get(f'/api/motif?id={key}')
				self.assertEqual(await res.json(), dict(item, id=key, user=True))
				for endpoint, data in [('show', {'id': key}), ('preview', {'px': px})]:
					res = await http.post('/api/motif/' + endpoint, json=data)
					self.assertEqual(res.status, 200)
					self.assertEqual(await asyncio.wait_for(frames.get(), 1), bytes.fromhex(px))
				res = await http.post('/api/motif/preview', json={'px': 'xyz'})
				self.assertEqual(res.status, 400)
				await http.post('/api/motif/delete', json={'id': key})
				res = await http.get('/api/motifs')
				self.assertEqual((await res.json())['user'], [])
		ble.disconnect.assert_awaited_once()
