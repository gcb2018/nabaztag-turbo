#!/usr/bin/env python3
"""Second login door for the rabbit: port 2222, passed on to the normal login (port 22) inside.

The normal login marks its traffic as urgent, and this Pi's wifi seems to choke on that.
Traffic through this door goes out unmarked."""
import asyncio
import os
import socket

LISTEN = int(os.environ.get("DOOR_PORT", "2222"))
TARGET = int(os.environ.get("DOOR_TARGET", "22"))


def plain(sock):
    """No urgent marking on what leaves through this socket."""
    for level, name in ((socket.IPPROTO_IP, "IP_TOS"), (socket.SOL_SOCKET, "SO_PRIORITY")):
        if hasattr(socket, name):
            try:
                sock.setsockopt(level, getattr(socket, name), 0)
            except OSError:
                pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def visitor(reader, writer):
    plain(writer.get_extra_info("socket"))
    try:
        inner_reader, inner_writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", TARGET), 10)
    except (OSError, asyncio.TimeoutError):
        writer.close()
        return
    await asyncio.gather(pipe(reader, inner_writer), pipe(inner_reader, writer))


async def main():
    server = await asyncio.start_server(visitor, "0.0.0.0", LISTEN, reuse_address=True)
    for sock in server.sockets:
        plain(sock)
    print(f"door open on {LISTEN}, passing to {TARGET}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
