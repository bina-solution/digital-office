"""words — the answers of this app's own screen, in the office's language (DGO-3868).

Every sentence is Hebrew in the source; on an English office it goes through english.py on the way OUT. Only on the
app itself: the link's own listener (`link_app`) and `/join` answer another office, whose screen says the same sentence
in ITS language, so what they answer stays as it was written.
"""
from __future__ import annotations

import os

from fastapi.responses import JSONResponse as PlainJSONResponse

import english
import said


def language() -> str:
    return said.office_language(os.environ.get("DGO_REGISTRY_DIR", "/registry"))


def in_office_words(v):
    return english.walk(v) if language() == "en" else v


class JSONResponse(PlainJSONResponse):
    """A JSON answer that is put in the office's words as it is SENT, by an app that says so (`app.state.own_screen`):
    a caller inside this process that reads `.body` gets the source's own."""

    def __init__(self, content=None, *args, **kwargs):
        self._said = content
        super().__init__(content, *args, **kwargs)

    async def __call__(self, scope, receive, send):
        if getattr(getattr(scope.get("app"), "state", None), "own_screen", False):
            told = in_office_words(self._said)
            if told is not self._said:
                self.body = self.render(told)
                self.headers["content-length"] = str(len(self.body))
        await super().__call__(scope, receive, send)
