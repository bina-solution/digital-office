# music — «מוזיקה», the DGO's music (DGO-3696): ACE-Step 1.5 (MIT) through acestep.cpp (MIT), on the processor.
# The engine is built here at a pinned commit; its three model files are in the image, pinned and checked: a start
# downloads nothing.
FROM debian:trixie-slim AS engine
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates cmake g++ make pkg-config libopenblas-dev \
 && rm -rf /var/lib/apt/lists/*
ARG ACE_COMMIT=dea01b490beb0a58dfd6d4b8d37bfb8392236176
RUN git clone -q https://github.com/ServeurpersoCom/acestep.cpp /src && cd /src && git checkout -q "${ACE_COMMIT}" \
 && git submodule update -q --init --recursive
# GGML_NATIVE=OFF: the image runs on machines it was not built on. The libraries go into the program itself.
RUN cd /src && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DGGML_BLAS=ON -DGGML_NATIVE=OFF -DBUILD_SHARED_LIBS=OFF \
 && cmake --build build -j2 --target ace-synth

FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates libopenblas0 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
# the models before the program (2.6 GB): a change of the engine or of our code downloads none of them again
COPY models.txt /opt/models/models.txt
RUN cd /opt/models && while read -r sha path url; do \
      case "${sha}" in ''|'#'*) continue ;; esac; \
      curl -fsSL --retry 5 -o "${path}" "${url}" && echo "${sha}  ${path}" | sha256sum -c - || exit 1; \
    done < models.txt
COPY --from=engine /src/build/ace-synth /opt/engine/ace-synth
COPY --from=engine /src/LICENSE /opt/engine/LICENSE
# a library the slim image lacks stops the build, not the first piece
RUN ldd /opt/engine/ace-synth && ! ldd /opt/engine/ace-synth | grep -q 'not found'
WORKDIR /app
COPY music ./music
COPY static ./static
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
EXPOSE 8080
CMD ["python", "-m", "music.app"]
