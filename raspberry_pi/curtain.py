"""Hello Fairy BLE transport, shared by the test picture and the motif editor."""

import asyncio

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError


CMD_UUID = "49535343-8841-43f4-a8d4-ecbe34729bb3"
SIZE = 20
PIXELS_PER_PACKET = 79


def packet(command, payload):
	data = bytes((0xAA, command, len(payload))) + payload
	return data + bytes((sum(data) & 0xFF,))


def picture_packets(frame):
	"""Convert the motif editor's row-major colour bytes to curtain packets."""
	if len(frame) != SIZE * SIZE:
		raise ValueError("Expected a 20×20 frame")
	for start in range(0, len(frame), PIXELS_PER_PACKET):
		payload = bytearray([1])  # DIY canvas slot
		for index in range(start, min(start + PIXELS_PER_PACKET, len(frame))):
			x, y = divmod(index, SIZE)  # Device order: down each string first.
			payload.extend((index >> 8, index & 0xFF, frame[y * SIZE + x]))
		yield packet(0xDA, payload)


def command_characteristic(client):
	cmd = client.services.get_characteristic(CMD_UUID)
	if cmd is None or not {'write', 'write-without-response'}.intersection(cmd.properties):
		raise RuntimeError("Hello Fairy command characteristic unavailable")
	return cmd, 'write-without-response' not in cmd.properties


async def upload(client, frame, brightness=100):
	cmd, response = command_characteristic(client)

	packets = list(picture_packets(frame))
	needed = max(map(len, packets))
	# BlueZ may initially report the default write limit during MTU negotiation.
	for _ in range(25):
		if cmd.max_write_without_response_size >= needed:
			break
		await asyncio.sleep(0.2)
	if cmd.max_write_without_response_size < needed:
		raise RuntimeError(f"BlueZ write limit: {cmd.max_write_without_response_size} bytes; "
		                   f"need {needed}. Check BlueZ version (5.62+) and negotiated MTU.")

	async def diy(action):
		level = brightness if action == 1 else 100
		await client.write_gatt_char(cmd, packet(0xD0, bytes((0, level, 100, action))), response=response)

	# Sequence and delays from fairy_ble.cpp (official app timing).
	await diy(3)  # Clear
	await asyncio.sleep(0.016)
	await diy(0)  # Draw
	await asyncio.sleep(0.250)
	for i, data in enumerate(packets):
		if i:
			await asyncio.sleep(0.300)
		await client.write_gatt_char(cmd, data, response=response)
	await asyncio.sleep(1.200)
	await diy(4)  # End
	await asyncio.sleep(0.020)
	await diy(1)  # Show
	await asyncio.sleep(0.200)
	if not client.is_connected:
		raise BleakError('Curtain disconnected during picture upload')


async def find_curtain(address, seen=None):
	if address and seen is None:
		return await BleakScanner.find_device_by_address(address)
	devices = await BleakScanner.discover(timeout=5, return_adv=True)
	curtains = {dev.address.upper(): (dev, adv) for dev, adv in devices.values()
	            if (adv.local_name or '').startswith('Hello Fairy') or dev.address.upper() == (address or '').upper()}
	if seen is not None:
		seen[:] = [dict(addr=dev.address, name=adv.local_name or '', rssi=adv.rssi) for dev,adv in curtains.values()]
	if address:
		return curtains[address.upper()][0] if address.upper() in curtains else None
	if len(curtains) > 1:
		raise RuntimeError('Multiple curtains found; select an address: ' + ', '.join(curtains))
	return next((dev for dev, adv in curtains.values()), None)


async def connect(address, *, seen=None):
	for attempt in range(1, 4):
		device = await find_curtain(address, seen)
		if device is None:
			error = "Curtain not found. Turn it on and disconnect the phone app or ESP32."
		else:
			address = device.address  # Rescan the same curtain after a dropped connection.
			print(f"Connecting to {address} and discovering GATT services ({attempt}/3) …")
			client = BleakClient(device, timeout=30)
			try:
				await client.connect()
				return client
			except (BleakError, OSError) as exc:
				error = str(exc) or type(exc).__name__
		if attempt == 3:
			raise RuntimeError(f"{error} (no picture sent)")
		print(f"{error}; scanning again in {2 * attempt} s …")
		await asyncio.sleep(2 * attempt)
