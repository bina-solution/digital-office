#!/bin/sh
# android-emulator's entrypoint (DGO-1797, package 11): the display first (Xvnc on :1, a window manager, websockify
# on 127.0.0.1:6081 — inside the container only), the AVD made once on its volume, then the supervisor, which serves
# the app's screen on :6080 (the tile: the state, start/stop and the live display, its websocket spliced to
# websockify) and starts the emulator only when asked and the heat allows (server/governor.py). Nothing here starts
# the device. Mounted from the checkout (docker-compose.yml), like server/: a change here needs no image build.
set -eu

# a restart keeps the container's files: the last run's display lock would stop Xvnc («already active»)
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
# THE GPU (DGO-2871): the machine's render node (hooks/prepare finds it, docker-compose.yml maps it) given to Xvnc for
# DRI3, so a GL program on this display draws on the GPU — TigerVNC's Xvnc does from 1.14 (the image's Ubuntu 26.04
# has 1.15). Before, the display had no GPU and the emulator drew every frame on the CPU: 4 fps on the Dell, the
# launcher «isn't responding» (msg 3196). An Xvnc that does not know the flag (an older image under this file) is
# started without it: unknown, it would not start at all.
gpu_node=""
if [ -n "${EMU_RENDER_NODE:-}" ] && [ -c "${EMU_RENDER_NODE}" ] && Xvnc -help 2>&1 | grep -q -- '-rendernode'; then
  gpu_node="${EMU_RENDER_NODE}"
fi
display() {   # [<render node>] — Xvnc on :1, and 0 once its socket is there (5 s at most)
  Xvnc :1 -geometry 540x1140 -depth 24 -SecurityTypes None -localhost yes -AlwaysShared -rfbport 5901 \
    ${1:+-rendernode "$1"} &
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -S /tmp/.X11-unix/X1 ] && return 0; sleep 0.5; done
  return 1
}
# a node it cannot open, Xvnc 1.15 only logs («Failed to initialize DRI3») and serves on without it (measured on the
# Dell); should one ever stop it, the display is started again without the node — never no display at all
if ! display "${gpu_node}" && [ -n "${gpu_node}" ]; then
  kill "$!" 2>/dev/null || true
  rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
  display "" || true
fi
fluxbox > /dev/null 2>&1 &
# …and what the display's GL really is, asked of it: the GPU's name (`-gpu host`), or Mesa's software renderer, or
# nothing (no glxinfo in an older image) — then the software GPU, which runs anywhere. Xvnc 1.15 takes a render node
# it can see even without the flag, so it is the node compose maps that decides. ANDROID_EMULATOR_GPU=off (.env)
# keeps the device on the software GPU whatever the display has. In host mode the emulator's Vulkan is off: it asks
# the machine's Vulkan first and fails on it (gfxstream: VK_ERROR_INCOMPATIBLE_DRIVER on the Dell's Intel and Radeon
# alike), and GL is what it draws with.
EMU_GPU=swiftshader_indirect
EMU_GPU_RENDERER="$(timeout 15 glxinfo -B 2>/dev/null | sed -n 's/^OpenGL renderer string: //p' | head -1)"
case "${EMU_GPU_MODE:-auto}:${EMU_GPU_RENDERER}" in
  off:*|*:|*:*llvmpipe*|*:*softpipe*|*:*[Ss]oftware*) ;;
  *) EMU_GPU=host ;;
esac
export EMU_GPU EMU_GPU_RENDERER
mkdir -p /root/.android
if [ "${EMU_GPU}" = host ]; then
  printf 'Vulkan = off\nGLDirectMem = off\n' > /root/.android/advancedFeatures.ini
else
  rm -f /root/.android/advancedFeatures.ini
fi
echo "android-emulator: the display draws with ${EMU_GPU_RENDERER:-no GL} → -gpu ${EMU_GPU}"
# the display's websocket only: the screen (server.py) serves the page and noVNC's files and splices /websockify
# here — a browser never reaches websockify itself (until 2026-11-13 it was the tile: a black desktop when off)
websockify "127.0.0.1:${EMU_VNC_WS_PORT:-6081}" localhost:5901 > /dev/null 2>&1 &

if [ ! -f "/root/.android/avd/${EMU_AVD:-dgo}.ini" ]; then
  echo no | avdmanager create avd -n "${EMU_AVD:-dgo}" \
    -k "system-images;android-35;google_apis;x86_64" -d pixel_6 --force > /dev/null
fi

# The device's hardware, set on EVERY start (an AVD made before this line gets it too): a 720×1600 screen at 320 dpi
# instead of the Pixel 6's 1080×2400 — on the software GPU (swiftshader) the CPU draws every pixel of every frame,
# and 56% fewer pixels is the largest saving that adds no heat (the owner, 2026-11-13: «still pretty slow»); no
# cameras, which the phone would poll. A changed screen does not match the saved snapshot: that one start is cold.
cfg="/root/.android/avd/${EMU_AVD:-dgo}.avd/config.ini"
if [ -f "${cfg}" ]; then
  [ -z "$(tail -c1 "${cfg}")" ] || printf '\n' >> "${cfg}"   # a key appended never fuses onto a last line
  # the skin too: a device skin (avdmanager's pixel_6) gives the screen its own size and hw.lcd.* would be ignored
  w="${EMU_LCD_WIDTH:-720}"; h="${EMU_LCD_HEIGHT:-1600}"
  for kv in "hw.lcd.width=${w}" "hw.lcd.height=${h}" "hw.lcd.density=${EMU_LCD_DENSITY:-320}" \
            "skin.name=${w}x${h}" "skin.path=_no_skin" "showDeviceFrame=no" \
            "hw.camera.back=none" "hw.camera.front=none"; do
    k="${kv%%=*}"
    if grep -q "^${k}[ ]*=" "${cfg}"; then sed -i "s|^${k}[ ]*=.*|${kv}|" "${cfg}"; else printf '%s\n' "${kv}" >> "${cfg}"; fi
  done
fi

exec python3 /app/server.py
