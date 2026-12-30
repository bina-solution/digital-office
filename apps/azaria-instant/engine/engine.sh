#!/bin/sh
# engine.sh — llama.cpp's server as a router: it holds one model at a time and changes it without a restart (brain/engine.mjs
# asks for it by name). A quarter of the machine's cores, never less than one; the card when there is one.
n=$(( $(nproc --all) / 4 )); [ "$n" -ge 1 ] || n=1
if [ -e /dev/dxg ] || [ -e /dev/dri/renderD128 ]; then export GGML_OPENVINO_DEVICE=GPU; else export GGML_OPENVINO_DEVICE=CPU; fi
export GGML_OPENVINO_COMPILED_MODEL_CACHE_DIR=/cache LD_LIBRARY_PATH="/usr/lib/wsl/lib:/app:${LD_LIBRARY_PATH:-}"
echo "engine: $GGML_OPENVINO_DEVICE, $n threads"
exec /app/llama-server --models-dir /models --models-max 1 --no-models-autoload -c 1024 -np 1 -t "$n" -ngl 99 --host 0.0.0.0 --port 8080
