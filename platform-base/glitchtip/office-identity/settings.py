"""settings.py — GlitchTip's own settings, with the office's door last in its middleware (DGO-3333, msg 4696).

The compose's glitchtip service loads this instead of glitchtip.settings (this directory mounted read-only at
/code/office_identity; its `command` exports DJANGO_SETTINGS_MODULE=office_identity.settings only when this file is
there to read); the worker and the migration keep GlitchTip's own. Every
setting is GlitchTip's; the one change is middleware.py beside this file, appended after Django's session and auth
middleware, which it needs. A door that cannot be imported leaves GlitchTip's settings exactly as they are, and its own
sign-in is the door.
"""
import sys

import glitchtip.settings as _glitchtip
from glitchtip.settings import MIDDLEWARE as _GLITCHTIP_MIDDLEWARE

# every setting is GlitchTip's own: the names Django reads from a settings module (its upper-case ones), bound by name
globals().update({name: value for name, value in vars(_glitchtip).items() if name.isupper()})

DOOR = "office_identity.middleware.OfficeIdentityMiddleware"

try:
    from office_identity import middleware as _door  # noqa: F401 — imported here so a broken door is no door
    MIDDLEWARE = [*_GLITCHTIP_MIDDLEWARE, DOOR]
except Exception as exc:  # noqa: BLE001 — GlitchTip starts whatever this file's neighbour says
    print(f"office identity: not installed, GlitchTip's own sign-in stands ({type(exc).__name__}: {exc})",
          file=sys.stderr, flush=True)
