"""What may leave this computer: one permission for each recipient and purpose, and all of them are off.

A permission holds for exactly what the person read. If the address or what is sent changes, it is a new question. The
permissions are in ``access.db``, so neither a restored backup nor a new administrator has one from before.

Captionarr has nothing to share with yet, so ``KNOWN`` is empty. Whoever adds a service adds it here and goes through
:meth:`Sharing.sending` before each connection, a repeated one included. See docs/PROVIDERS.md.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from dataclasses import astuple, dataclass

from .access import Access, Refused


@dataclass(frozen=True)
class Share:
    recipient: str
    purpose: str
    address: str  # the name of the computer that gets it
    sends: str  # what leaves, in words for a person

    @property
    def id(self) -> str:
        return hashlib.sha256(json.dumps(astuple(self)).encode()).hexdigest()

    @property
    def about(self) -> str:
        return f"{self.recipient}: {self.purpose}"


KNOWN: tuple[Share, ...] = ()


@dataclass(frozen=True)
class Choice:
    id: str
    recipient: str
    purpose: str
    address: str
    sends: str
    allowed: bool


class Sharing:
    def __init__(self, access: Access, known: tuple[Share, ...] = KNOWN):
        self.access, self.known = access, known

    def choices(self) -> tuple[Choice, ...]:
        return tuple(Choice(s.id, *astuple(s), self.access.permitted(s.id)) for s in self.known)

    def choose(self, token: str, id: str, allow: bool) -> None:
        """Allowing needs the password of a short while ago. Taking it back does not."""
        share = next((s for s in self.known if s.id == id), None)
        if share is None:
            raise Refused("share")
        self.access.permit(token, share.id, share.about, allow)

    @contextlib.contextmanager
    def sending(self, share: Share):
        """Around one connection. Without a permission, or if it cannot be recorded, nothing inside is reached."""
        if share not in self.known or not self.access.permitted(share.id):
            raise Refused("permission")
        with self.access.record.doing("send", about=share.about):
            yield
