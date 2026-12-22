#!/bin/sh
# Pick the caption backend, then start lens.
#
# Default is hybrid: RAM++ photo tags plus a written caption. The tags are what
# the gallery filters, and what the Compare tab assembles three ways.
# With nothing else set, Florence writes the sentence (hybrid:ram+florence2).
# OLLAMA_URL and OLLAMA_MODEL, or COMFYUI_URL and COMFYUI_MODEL, replace Florence
# (hybrid:ram+openai-compat). RAM++ runs in the lens container, on GPU when one
# is passed through and on CPU otherwise.
# Lens rewrites every finished caption with qwen3:8b on OLLAMA_URL.
# OLLAMA_REFINE_MODEL names a different rewriter. It does not replace Florence
# when no vision model was named. ARGUS_LENS_REFINE=off keeps the assembled caption.
# With no Ollama URL, refinement stays off: this container has no local Ollama.
# WD14 stays available for a booru or anime checkpoint:
#   ARGUS_LENS_BACKEND=hybrid                         WD14 tags + Florence
#   ARGUS_LENS_BACKEND=hybrid:wd14+openai-compat      WD14 tags + the vision server above
#   ARGUS_LENS_BACKEND=florence2                      prose only, no tags
#   ARGUS_LENS_BACKEND=openai-compat                  the vision server only, no tags
# OLLAMA_URL and COMFYUI_URL fall back to the suite-wide ARGUS_OLLAMA_URL and
# ARGUS_COMFYUI_URL (compose.yaml).
set -eu

v1() {
  url=${1%/}
  case "$url" in
    */v1) printf '%s\n' "$url" ;;
    *) printf '%s/v1\n' "$url" ;;
  esac
}

# Compose falls back to the suite-wide ARGUS_OLLAMA_URL / ARGUS_COMFYUI_URL, where
# "off" or "none" turns a peer off (argus_cortex.peers). Treat those as unset.
peer_off() {
  case "$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')" in
    off|none) return 0 ;;
  esac
  return 1
}
if peer_off "${OLLAMA_URL:-}"; then OLLAMA_URL=; fi
if peer_off "${COMFYUI_URL:-}"; then COMFYUI_URL=; fi

# ComfyUI supplies prose only when its model is named. A bare URL must not
# hide an Ollama vision model that is ready to use.
if [ -z "${ARGUS_LENS_OPENAI_COMPAT_BASE_URL:-}" ]; then
  if [ -n "${COMFYUI_URL:-}" ] && [ -n "${COMFYUI_MODEL:-}" ]; then
    ARGUS_LENS_OPENAI_COMPAT_BASE_URL=$(v1 "$COMFYUI_URL")
  elif [ -n "${OLLAMA_URL:-}" ] && [ -n "${OLLAMA_MODEL:-}" ]; then
    ARGUS_LENS_OPENAI_COMPAT_BASE_URL=$(v1 "$OLLAMA_URL")
  fi
fi

if [ -z "${ARGUS_LENS_OPENAI_COMPAT_MODEL:-}" ]; then
  if [ -n "${COMFYUI_URL:-}" ] && [ -n "${COMFYUI_MODEL:-}" ]; then
    ARGUS_LENS_OPENAI_COMPAT_MODEL=$COMFYUI_MODEL
  elif [ -n "${OLLAMA_MODEL:-}" ] && [ -n "${OLLAMA_URL:-}${ARGUS_LENS_OPENAI_COMPAT_BASE_URL:-}" ]; then
    ARGUS_LENS_OPENAI_COMPAT_MODEL=$OLLAMA_MODEL
  fi
fi

if [ -n "${ARGUS_LENS_OPENAI_COMPAT_BASE_URL:-}" ]; then
  export ARGUS_LENS_OPENAI_COMPAT_BASE_URL
fi
if [ -n "${ARGUS_LENS_OPENAI_COMPAT_MODEL:-}" ]; then
  export ARGUS_LENS_OPENAI_COMPAT_MODEL
fi

if [ -z "${ARGUS_LENS_OPENAI_COMPAT_PROMPT:-}" ] && [ -n "${ARGUS_LENS_OPENAI_COMPAT_BASE_URL:-}" ] && [ -n "${ARGUS_LENS_OPENAI_COMPAT_MODEL:-}" ]; then
  ARGUS_LENS_OPENAI_COMPAT_PROMPT=straightforward
  export ARGUS_LENS_OPENAI_COMPAT_PROMPT
fi

# Match argus_lens.refine.refine_opted_out. An empty value leaves refinement on.
refine_off=0
case "$(printf '%s' "${ARGUS_LENS_REFINE:-}" | tr '[:upper:]' '[:lower:]')" in
  0|false|no|off|none) refine_off=1 ;;
esac

if [ "$refine_off" -eq 1 ]; then
  ARGUS_LENS_REFINE=off
  export ARGUS_LENS_REFINE
else
  if [ -z "${ARGUS_LENS_REFINE_BASE_URL:-}" ] && [ -n "${OLLAMA_URL:-}" ]; then
    ARGUS_LENS_REFINE_BASE_URL=$(v1 "$OLLAMA_URL")
    export ARGUS_LENS_REFINE_BASE_URL
  fi
  if [ -z "${ARGUS_LENS_REFINE_MODEL:-}" ] && [ -n "${OLLAMA_REFINE_MODEL:-}" ]; then
    ARGUS_LENS_REFINE_MODEL=$OLLAMA_REFINE_MODEL
    export ARGUS_LENS_REFINE_MODEL
  fi
  if [ -n "${ARGUS_LENS_REFINE_BASE_URL:-}" ] && [ -z "${ARGUS_LENS_REFINE_MODEL:-}" ]; then
    ARGUS_LENS_REFINE_MODEL=qwen3:8b
    export ARGUS_LENS_REFINE_MODEL
  fi
  if [ -z "${ARGUS_LENS_REFINE_BASE_URL:-}" ]; then
    ARGUS_LENS_REFINE=off
    export ARGUS_LENS_REFINE
  fi
fi

if [ -z "${ARGUS_LENS_BACKEND:-}" ]; then
  if [ -n "${ARGUS_LENS_OPENAI_COMPAT_BASE_URL:-}" ] && [ -n "${ARGUS_LENS_OPENAI_COMPAT_MODEL:-}" ]; then
    ARGUS_LENS_BACKEND=hybrid:ram+openai-compat
  else
    ARGUS_LENS_BACKEND=hybrid:ram+florence2
  fi
fi
export ARGUS_LENS_BACKEND

echo "lens backend: ${ARGUS_LENS_BACKEND}" >&2
case "${ARGUS_LENS_BACKEND}" in
  hybrid | *wd14*) echo "tags: wd14" >&2 ;;
  *ram*) echo "tags: ram++" >&2 ;;
esac
if [ -n "${ARGUS_LENS_OPENAI_COMPAT_MODEL:-}" ]; then
  echo "prose: ${ARGUS_LENS_OPENAI_COMPAT_MODEL} at ${ARGUS_LENS_OPENAI_COMPAT_BASE_URL}" >&2
fi
if [ "${ARGUS_LENS_REFINE:-}" = "off" ]; then
  echo "refine: off" >&2
elif [ -n "${ARGUS_LENS_REFINE_MODEL:-}" ]; then
  echo "refine: ${ARGUS_LENS_REFINE_MODEL} at ${ARGUS_LENS_REFINE_BASE_URL}" >&2
fi

# Lens binds 127.0.0.1 unless told otherwise (0.12+); the lightbox container and the published port need it
# on every interface of this container.
exec argus-lens serve --host 0.0.0.0 --port 8100 --cors
