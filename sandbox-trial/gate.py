"""Draft: the only way out of a fence. One gate, one port, one list of exact names. Nothing but CONNECT to port 443."""
import asyncio, re
from contextlib import suppress

ASK = re.compile(rb"CONNECT ([a-z0-9.-]{1,253}):443 HTTP/1\.[01]\r\n", re.I)


async def _pour(reader, writer):
    with suppress(OSError):
        while data := await reader.read(1 << 16):
            writer.write(data)
            await writer.drain()
    with suppress(OSError, RuntimeError):
        writer.write_eof()


async def gate(hosts, refused, connect=asyncio.open_connection):
    """Serve on 127.0.0.1. `hosts`: the exact names that may be reached. `refused(name)` is told of every other."""
    async def one(reader, writer):
        out = None
        try:
            async with asyncio.timeout(20):
                head = await reader.readuntil(b"\r\n\r\n")
                found = ASK.match(head)
                name = found[1].decode().lower() if found else ""
                if name not in hosts:
                    refused(name or head[:80].decode("latin-1"))
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return await writer.drain()
                far, out = await connect(name, 443)
            writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
            await asyncio.gather(_pour(reader, out), _pour(far, writer))
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            for w in (writer, out):
                w and w.close()
    return await asyncio.start_server(one, "127.0.0.1", 0)


if __name__ == "__main__":  # gate.py <file for the port> <name> ...
    import os, sys

    async def main():
        server = await gate(set(sys.argv[2:]), lambda name: print("refused", name, flush=True))
        with open(sys.argv[1] + ".new", "w") as f:
            f.write(str(server.sockets[0].getsockname()[1]))
        os.rename(sys.argv[1] + ".new", sys.argv[1])
        await server.serve_forever()

    asyncio.run(main())
