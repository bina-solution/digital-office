#!/usr/bin/env bash
# engine-python.sh <jniLibs> <assets/python.zip> <abi>… — THE PYTHON ENGINE OF THE PHONE APP (DGO-4049)
#
# An app of the office whose manifest says `runtime: {engine: python}` runs its own code, unchanged, with no container
# (platform/golib/run). On a computer that takes the python3 that is there; a phone has none, so the APK carries it:
# python.org's own Android release, taken by its pinned SHA-256 and never built here.
#
#   <jniLibs>/<abi>     libpython-engine.so (the program: engine-python.c, linked by the NDK) and the release's
#                       libraries. Android runs a program only from the APK's library folder, and only as lib*.so.
#   <assets/python.zip> the standard library with its modules, unpacked by the app into its own files (PYTHONHOME), and
#                       the time zones, which Android keeps in a form Python does not read. Its .dgo-engine is the hash
#                       of it all: another one is another unpack. An APK of two ABIs has one, with the modules of both,
#                       whose names tell them apart.
#
# Left out: the tests, IDLE, Tk, pip and the build's own files — four fifths of the release, and no app's.
#
#   DGO_ENGINE_CACHE   where the two downloads are kept (default: ci-artifacts/android/engines)
#   DGO_ANDROID_NDK    an NDK that is already here; without it, the SDK's (ANDROID_HOME), installed when it is missing
set -euo pipefail

[ $# -ge 3 ] || { sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2; }
jni="$1" zip="$2"; shift 2
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
die() { echo "engine-python.sh: $*" >&2; exit 1; }

# The release, checked on 2026-12-24 against its Sigstore signature (the 3.14 release manager's).
version=3.14.11
pinned() {   # sets arch and sha
  case "$1" in
    arm64-v8a) arch=aarch64; sha=7d4ee7897a964d7045a4f0938d19491583a5e747165d69ad25dfa038189e8ab4 ;;
    x86_64) arch=x86_64; sha=01b813a6500a0408a5294883dec293ccd8aff1c8a906e4701aa097176c4b0cd0 ;;
    *) die "an ABI is arm64-v8a or x86_64, not $1" ;;
  esac
}
for abi in "$@"; do pinned "${abi}"; done
zones=tzdata-2026.6-py2.py3-none-any.whl
zones_sha=0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec
zones_url=https://files.pythonhosted.org/packages/0a/66/9a06c2227fedfd4919f0eaaa8b94377d9730882a7e4f95823c9a331ab5e1
ndk_version=27.2.12479018
api=26   # the app's minSdk (app/build.gradle)

cache="${DGO_ENGINE_CACHE:-$(git -C "${here}" rev-parse --show-toplevel)/ci-artifacts/android/engines}"
mkdir -p "${cache}" "${jni}" "$(dirname "${zip}")"
jni="$(cd "${jni}" && pwd)"; zip="$(cd "$(dirname "${zip}")" && pwd)/$(basename "${zip}")"
work="$(mktemp -d)"; trap 'rm -rf "${work}"' EXIT

fetch() {   # fetch <url> <file> <sha256>: the cache's when it is the pinned one, else the network's, checked before it is kept
  if [ -f "${cache}/$2" ] && echo "$3  ${cache}/$2" | sha256sum -c --quiet - 2>/dev/null; then return 0; fi
  curl -fsSL --retry 3 --max-time 600 -o "${work}/$2" "$1/$2" || die "$2 was not fetched from $1"
  echo "$3  ${work}/$2" | sha256sum -c --quiet - || die "$2 is not the pinned one"
  mv "${work}/$2" "${cache}/$2"
}
fetch "${zones_url}" "${zones}" "${zones_sha}"

ndk="${DGO_ANDROID_NDK:-${ANDROID_HOME:?an SDK or DGO_ANDROID_NDK is needed}/ndk/${ndk_version}}"
bin="${ndk}/toolchains/llvm/prebuilt/linux-x86_64/bin"
if [ ! -d "${bin}" ] && [ -z "${DGO_ANDROID_NDK:-}" ]; then
  echo "engine-python.sh: the NDK ${ndk_version} (once)"
  sdk="$(command -v sdkmanager || echo "${ANDROID_HOME}/cmdline-tools/latest/bin/sdkmanager")"
  "${sdk}" --install "ndk;${ndk_version}" > /dev/null < <(yes)
fi
[ -d "${bin}" ] || die "no compiler at ${bin}"

libs=(libpython3.14.so libssl_python.so libcrypto_python.so libsqlite3_python.so)
stds=()
for abi in "$@"; do
  pinned "${abi}"
  release="python-${version}-${arch}-linux-android.tar.gz"
  fetch "https://www.python.org/ftp/python/${version}" "${release}" "${sha}"
  mkdir -p "${work}/${abi}" "${jni}/${abi}"
  tar -xzf "${cache}/${release}" -C "${work}/${abi}" ./prefix/lib
  from="${work}/${abi}/prefix/lib" lib="${jni}/${abi}"

  # the program and the libraries it stands on
  for l in "${libs[@]}"; do install -m 755 "${from}/${l}" "${lib}/${l}"; done
  # All four are the program's own needs, found beside it ($ORIGIN): a module of the standard library names three of them,
  # from a folder where the linker would not look, and one that is already loaded is not looked for. 16 KB pages, as the
  # release itself has and Play asks.
  "${bin}/${arch}-linux-android${api}-clang" -O2 -s -pie -o "${lib}/libpython-engine.so" "${here}/engine-python.c" -L"${lib}" -Wl,--no-as-needed \
    -lpython3.14 -lssl_python -lcrypto_python -lsqlite3_python -Wl,-rpath,'$ORIGIN' -Wl,-z,max-page-size=16384

  # the standard library
  std="${from}/python3.14"
  rm -rf "${std}"/{test,idlelib,tkinter,turtledemo,turtle.py,ensurepip,pydoc_data,config-3.14-*,build-details.json}
  rm -f "${std}"/lib-dynload/{_test,_ctypes_test,_xxtestfuzz}*.so
  stds+=("${std}")
  echo "the Python engine ${version} for ${abi}: $(du -ck "${lib}/libpython-engine.so" "${libs[@]/#/${lib}/}" | tail -1 | cut -f1) KB of programs"
done
python3 -I - "${cache}/${zones}" "${zip}" "${version}" "${stds[@]}" <<'PY'
import hashlib, pathlib, sys, zipfile
zones, out, version = sys.argv[1:4]
files = {}
for std in map(pathlib.Path, sys.argv[4:]):
    for p in std.rglob("*"):
        if p.is_file():
            n, b = p.relative_to(std.parent.parent).as_posix(), p.read_bytes()
            if files.setdefault(n, b) != b:
                sys.exit(f"{n} is not the same for every ABI")
with zipfile.ZipFile(zones) as z:
    for n in z.namelist():
        if not n.endswith("/"):
            files["lib/python3.14/site-packages/" + n] = z.read(n)
whole = hashlib.sha256(b"".join(n.encode() + hashlib.sha256(files[n]).digest() for n in sorted(files))).hexdigest()
files[".dgo-engine"] = f"{version} {whole}\n".encode()
with zipfile.ZipFile(out, "w") as z:
    for n in sorted(files):   # one date for all: the same release is the same file
        z.writestr(zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)), files[n], zipfile.ZIP_DEFLATED, 9)
print(f"assets/python.zip: {pathlib.Path(out).stat().st_size} bytes, {len(files)} files")
PY
