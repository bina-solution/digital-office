"""words — every JSON answer of this app, in the office's language as it is SENT (english.py, DGO-3868): a caller inside
the process that reads `.body` — a refusal kept as an event's detail — gets the source's own words."""
from __future__ import annotations

from fastapi.responses import JSONResponse as PlainJSONResponse

import english


class JSONResponse(PlainJSONResponse):
    def __init__(self, content=None, *args, **kwargs):
        self._said = content
        super().__init__(content, *args, **kwargs)

    async def __call__(self, scope, receive, send):
        told = english.answer(self._said)
        if told is not self._said:
            self.body = self.render(told)
            self.headers["content-length"] = str(len(self.body))
        await super().__call__(scope, receive, send)
