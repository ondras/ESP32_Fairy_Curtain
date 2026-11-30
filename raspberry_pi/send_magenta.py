"""Send a magenta 20×20 test picture to a powered-on Hello Fairy curtain."""

import argparse
import asyncio

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError


CMD_UUID = "49535343-8841-43f4-a8d4-ecbe34729bb3"
SIZE = 20
MAGENTA = 150  # The curtain encodes hue in half-degrees.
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


async def upload(client, frame):
	cmd = client.services.get_characteristic(CMD_UUID)
	if cmd is None or "write-without-response" not in cmd.properties:
		raise RuntimeError("Hello Fairy command characteristic unavailable")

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
		await client.write_gatt_char(cmd, packet(0xD0, bytes((0, 100, 100, action))), response=False)

	# Sequence and delays from fairy_ble.cpp (official app timing).
	await diy(3)  # Clear
	await asyncio.sleep(0.016)
	await diy(0)  # Draw
	await asyncio.sleep(0.250)
	for i, data in enumerate(packets):
		if i:
			await asyncio.sleep(0.300)
		await client.write_gatt_char(cmd, data, response=False)
	await asyncio.sleep(1.200)
	await diy(4)  # End
	await asyncio.sleep(0.020)
	await diy(1)  # Show
	await asyncio.sleep(0.200)


async def find_curtain(address):
	if address:
		device = await BleakScanner.find_device_by_address(address)
	else:
		devices = await BleakScanner.discover(timeout=5, return_adv=True)
		curtains = [dev for dev, adv in devices.values() if (adv.local_name or "").startswith("Hello Fairy")]
		if len(curtains) > 1:
			raise RuntimeError("Multiple curtains found; use --address with one of: " +
			                   ", ".join(dev.address for dev in curtains))
		device = next(iter(curtains), None)
	return device

async def main(address):
	for attempt in range(1, 4):
		device = await find_curtain(address)
		if device is None:
			error = "Curtain not found. Turn it on and disconnect the phone app or ESP32."
		else:
			address = device.address  # Rescan the same curtain after a dropped connection.
			print(f"Connecting to {address} and discovering GATT services ({attempt}/3) …")
			client = BleakClient(device, timeout=30)
			try:
				await client.connect()
				break
			except (BleakError, OSError) as exc:
				error = str(exc) or type(exc).__name__
		if attempt == 3:
			raise RuntimeError(f"{error} (no picture sent)")
		print(f"{error}; scanning again in {2 * attempt} s …")
		await asyncio.sleep(2 * attempt)

	try:
		print("GATT services discovered; starting picture upload …")
		await upload(client, bytes([MAGENTA]) * (SIZE * SIZE))
	finally:
		await client.disconnect()
	print("Magenta picture sent.")


if __name__ == "__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--address", help="Bluetooth address of the curtain (default: discover by name)")
	try:
		asyncio.run(main(parser.parse_args().address))
	except (BleakError, OSError, RuntimeError) as error:
		parser.exit(1, f"BLE test failed: {error or type(error).__name__}\n")
