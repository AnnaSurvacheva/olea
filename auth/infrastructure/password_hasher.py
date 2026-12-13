"""Argon2id adapter with async methods that run outside the event loop."""

import asyncio
from collections.abc import Callable
from concurrent.futures import Executor
from contextvars import copy_context

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from auth.domain.exceptions import PasswordServiceBusy


class Argon2PasswordHasher:
    """Implements the PasswordHasher port with Argon2id."""

    def __init__(
        self,
        time_cost: int,
        memory_cost: int,
        parallelism: int,
        *,
        executor: Executor | None = None,
        max_outstanding: int = 4,
    ) -> None:
        self._executor = executor
        self._slots = asyncio.BoundedSemaphore(max_outstanding)
        self._hasher = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
        )

    def hash(self, password: str) -> str:
        """Return an Argon2id hash of the password."""
        return self._hasher.hash(password)

    def verify(self, password: str, hashed_password: str) -> bool:
        """Return True if the password matches the hash."""
        try:
            return self._hasher.verify(hashed_password, password)
        except (InvalidHashError, VerifyMismatchError):
            return False

    def needs_rehash(self, hashed_password: str) -> bool:
        """Return True if the hash should be rebuilt with current parameters."""
        return self._hasher.check_needs_rehash(hashed_password)

    async def hash_in_thread(self, password: str) -> str:
        """Hash in a worker thread so the event loop stays free."""
        return await self._run(self.hash, password)

    async def verify_in_thread(self, password: str, hashed_password: str) -> bool:
        """Verify in a worker thread so the event loop stays free."""
        return await self._run(self.verify, password, hashed_password)

    async def _run[T](self, operation: Callable[..., T], *arguments: str) -> T:
        if self._slots.locked():
            raise PasswordServiceBusy()
        await self._slots.acquire()
        try:
            work = asyncio.get_running_loop().run_in_executor(
                self._executor, copy_context().run, operation, *arguments
            )
        except BaseException:
            self._slots.release()
            raise

        def release_slot(done: asyncio.Future[T]) -> None:
            self._slots.release()
            if not done.cancelled():
                done.exception()

        work.add_done_callback(release_slot)
        # A disconnected request does not free a slot while its Argon2 work runs.
        return await asyncio.shield(work)
