"""The JSON-RPC 2.0 client shared by the Codex and ACP adapters (ARCHITECTURE §3).

It sends `"jsonrpc": "2.0"` and does not require it back (Codex omits it on the wire).
"""
import asyncio
import logging

from .process import NotRunning

log = logging.getLogger("agent_room")


class RpcError(Exception):
    """The CLI answered a request with an error: it did not do what was asked."""

    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class Exited(ConnectionError):
    """The CLI went away before it answered."""


class JsonRpc:
    def __init__(self, write, on_request, on_notification):
        """`write(dict)` sends one message. `on_request(method, params)` answers a server→client request:
        it returns the result or raises RpcError. `on_notification(method, params)` takes the rest."""
        self._write, self._on_request, self._on_notification = write, on_request, on_notification
        self._next, self._pending, self._methods, self.tasks, self.closed = 0, {}, {}, set(), None

    async def call(self, method, params):
        if self.closed:
            raise NotRunning(self.closed)  # nothing was written
        self._next += 1
        rid, fut = self._next, asyncio.get_running_loop().create_future()
        self._pending[rid], self._methods[rid] = fut, method
        try:
            await self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            return await fut
        finally:
            self._pending.pop(rid, None)
            self._methods.pop(rid, None)

    def waiting(self, method) -> bool:
        """Whether a call of `method` is sent and unanswered. Its answer counts from the line that brings it: the
        reader settles it before it reads the next line, whenever the waiting caller gets to run."""
        return any(self._methods.get(rid) == method and not fut.done() for rid, fut in self._pending.items())

    async def notify(self, method, params=None):
        await self._write({"jsonrpc": "2.0", "method": method, **({} if params is None else {"params": params})})

    async def feed(self, message) -> bool:
        """Take one message from the CLI. False if it is none of a request, a notification or an awaited response."""
        method, rid = message.get("method"), message.get("id")
        if isinstance(method, str) and "id" in message:
            task = asyncio.create_task(self._serve(rid, method, message.get("params")))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        elif isinstance(method, str):
            await self._on_notification(method, message.get("params"))
        elif type(rid) is int and rid in self._pending and not self._pending[rid].done():
            error = message.get("error")
            if "result" in message and error is None:
                self._pending[rid].set_result(message["result"])
            elif "result" not in message and isinstance(error, dict) and type(error.get("code")) is int \
                    and isinstance(error.get("message"), str):
                self._pending[rid].set_exception(RpcError(error["code"], error["message"]))
            else:
                return False  # neither a result nor a well-formed error: the request waits for a valid answer
        else:
            return False
        return True

    async def _serve(self, rid, method, params):
        try:
            reply = {"result": await self._on_request(method, params)}
        except RpcError as e:
            reply = {"error": {"code": e.code, "message": e.message}}
        except Exception as e:
            log.error("adapter failed to answer %s: %r", method, type(e).__name__)
            reply = {"error": {"code": -32603, "message": "internal error"}}
        try:
            await self._write({"jsonrpc": "2.0", "id": rid, **reply})
        except Exception:  # the CLI is gone; nobody is waiting for the answer
            pass

    def close(self, reason):
        """The CLI is gone: every pending call fails, and every request it made is abandoned."""
        self.closed = reason
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(Exited(reason))
        for task in self.tasks:
            task.cancel()
