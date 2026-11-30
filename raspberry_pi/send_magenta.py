"""Send a magenta 20×20 test picture to a powered-on Hello Fairy curtain."""

import argparse
import asyncio

from bleak.exc import BleakError
from curtain import SIZE, connect, upload


async def main(address):
	client = await connect(address)
	try:
		print("GATT services discovered; starting picture upload …")
		await upload(client, bytes([150]) * (SIZE * SIZE))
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
