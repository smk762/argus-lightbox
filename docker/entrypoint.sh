#!/bin/sh
# Listen on :3000 immediately, caption PHOTOS_DIR, and keep serving.
# The gallery replaces the status page once index.json is written.
# LIGHTBOX_MODE=serve runs only the web server (no lens token needed);
# LIGHTBOX_MODE=bake runs only the one-shot folder bake and exits.
set -eu

mode="${LIGHTBOX_MODE:-both}"
server_pid=""
bake_pid=""

# sh runs a trap only once its foreground command ends, and as PID 1 it ignores a SIGTERM it has no trap for. So the
# server and the bake both run in the background, and `wait` lets `docker stop` reach them at once.
shutdown() {
  trap '' TERM INT
  for pid in $bake_pid $server_pid; do
    kill "$pid" 2>/dev/null || true
  done
  for pid in $bake_pid $server_pid; do
    wait "$pid" 2>/dev/null || true
  done
  exit "$1"
}

run_serve() {
  mkdir -p /var/lib/lightbox/data
  exec env -u ARGUS_LENS_API_TOKEN -u LENS_API_TOKEN \
    python -m lightbox_bake.serve \
      --html /usr/share/lightbox/html \
      --data /var/lib/lightbox/data \
      --cache /var/lib/lightbox/cache \
      --host 0.0.0.0 \
      --port 3000
}

run_bake() {
  if [ ! -d "${PHOTOS_DIR:-}" ]; then
    echo "photo folder ${PHOTOS_DIR:-<unset>} is not mounted." >&2
    echo "docker compose uses ~/Pictures (or %USERPROFILE%\\Pictures) unless PHOTOS_DIR is set." >&2
    return 1
  fi

  mkdir -p /var/lib/lightbox/data
  # Checked here: under `set -u` an unset variable ends the whole shell, and the server with it, even in `run_bake || true`.
  if [ -z "${LENS_URL:-}" ]; then
    echo "LENS_URL is not set, so no photo was captioned. Set it to the lens server's address." |
      tee /var/lib/lightbox/data/error.txt >&2
    return 1
  fi

  echo "photos: ${PHOTOS_DIR}"
  echo "lens:   ${LENS_URL}"
  rm -f /var/lib/lightbox/data/error.txt

  set -- lightbox-bake folder \
    --photos "$PHOTOS_DIR" \
    --out /var/lib/lightbox/data \
    --lens-url "$LENS_URL" \
    --cache /var/lib/lightbox/cache
  if [ -n "${PHOTOS_LIMIT:-}" ]; then
    set -- "$@" --limit "$PHOTOS_LIMIT"
  fi
  if [ "${RECAPTION:-}" = "1" ]; then
    set -- "$@" --recaption
  fi

  "$@" &
  bake_pid=$!
  bake_status=0
  wait "$bake_pid" || bake_status=$?
  bake_pid=""
  if [ "$bake_status" -ne 0 ]; then
    echo "Captioning failed. The log above has the reason." > /var/lib/lightbox/data/error.txt
    return 1
  fi
}

case "$mode" in
  serve)
    run_serve
    ;;
  bake)
    trap 'shutdown 143' TERM
    trap 'shutdown 130' INT
    run_bake
    exit $?
    ;;
  both)
    if [ ! -d "${PHOTOS_DIR:-}" ]; then
      echo "photo folder ${PHOTOS_DIR:-<unset>} is not mounted." >&2
      echo "docker compose uses ~/Pictures (or %USERPROFILE%\\Pictures) unless PHOTOS_DIR is set." >&2
      exit 1
    fi

    mkdir -p /var/lib/lightbox/data
    trap 'shutdown 143' TERM
    trap 'shutdown 130' INT
    env -u ARGUS_LENS_API_TOKEN -u LENS_API_TOKEN \
      python -m lightbox_bake.serve \
        --html /usr/share/lightbox/html \
        --data /var/lib/lightbox/data \
        --cache /var/lib/lightbox/cache \
        --host 0.0.0.0 \
        --port 3000 &
    server_pid=$!

    run_bake || true
    wait "$server_pid"
    ;;
  *)
    echo "unknown LIGHTBOX_MODE: $mode (expected serve, bake, or both)" >&2
    exit 1
    ;;
esac
