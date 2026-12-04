#!/usr/bin/env bash
#
# serve.sh — Unified DeerFlow service launcher
#
# Usage:
#   ./scripts/serve.sh [--dev|--prod] [--daemon] [--stop|--restart]
#
# Modes:
#   --dev       Development mode with hot-reload (default)
#   --prod      Production mode, pre-built frontend, no hot-reload
#   --daemon    Run all services in background (nohup), exit after startup
#
# Actions:
#   --skip-install        Skip dependency installation (faster restart)
#   --skip-frontend-build With --prod, reuse the existing .next build via `next start`
#                         instead of `next build` (opt-in; fails if no build exists)
#   --stop                Stop all running services and exit
#   --restart             Stop all services, then start with the given mode flags
#
# Examples:
#   ./scripts/serve.sh --dev                 # Gateway dev, hot reload
#   ./scripts/serve.sh --prod                # Gateway prod
#   ./scripts/serve.sh --dev --daemon        # Gateway dev, background
#   ./scripts/serve.sh --stop                # Stop all services
#   ./scripts/serve.sh --restart --dev       # Restart dev services
#
# Must be run from the repo root directory.

set -e

REPO_ROOT="$(builtin cd "$(dirname "${BASH_SOURCE[0]}")/.." >/dev/null 2>&1 && pwd -P)"
cd "$REPO_ROOT"

# _pick_python — restored from upstream (bytedance/main fcb1c88e5, env-probe fix).
# EAI previously dropped it in favor of inline `command -v` chains; it is wired
# back in below (PYTHON_BIN / DETECT_PYTHON) so the Windows Store-alias fix applies.
# EAI-CUSTOM: the naive `set -a; source .env` block that used to live here was
# superseded by upstream's dotenv_exports.py loader below; the EAI Windows host
# path overrides now run right after it (they must win over .env's container paths).
_pick_python() {
    local candidate
    for candidate in python3 python py; do
        # Probe through `env` as well: the frontend is launched as
        # `env BETTER_AUTH_SECRET=... pnpm run preview ...` (FRONTEND_CMD below), and
        # on Windows/Git Bash the Microsoft Store python aliases under WindowsApps
        # are skipped by Bash's own PATH lookup yet still resolved (and fail to
        # exec) inside /usr/bin/env. A bare "$candidate" probe passes while the
        # real launch dies with: env: 'python3': No such file or directory
        if command -v "$candidate" >/dev/null 2>&1 \
            && "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info.major >= 3 else 1)' >/dev/null 2>&1 \
            && env "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info.major >= 3 else 1)' >/dev/null 2>&1; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

# ── Load .env ────────────────────────────────────────────────────────────────

# .env is data, not a script: sourcing it turned `$$` into this shell's PID, ran
# backticks and `$(...)`, and ran the second word of an unquoted value with a
# space as a command. dotenv_exports.py parses it like python-dotenv, keeping the
# launcher's `$NAME` / `${NAME:-default}` / leading `~` expansion and its
# precedence over inherited variables, and prints shell-quoted exports.
if [ -f "$REPO_ROOT/.env" ]; then
    if ! DOTENV_PYTHON="$(_pick_python)"; then
        echo "✗ Python 3 is required to read .env." >&2
        exit 1
    fi
    DOTENV_EXPORTS="$("$DOTENV_PYTHON" "$REPO_ROOT/scripts/dotenv_exports.py" "$REPO_ROOT/.env")" || exit 1
    eval "$DOTENV_EXPORTS"
    unset DOTENV_PYTHON DOTENV_EXPORTS
fi

# EAI-CUSTOM: Override Docker-specific paths for local dev on the Windows host (non-Docker runs).
# The .env file ships with container paths like /app/config.yaml; on the host
# those paths don't exist and MSYS2 may mangle them into Git-installation paths.
# Positioned AFTER the .env load above so these overrides win over .env values.
# EAI-CUSTOM (upstream-sync 2026-11-08): DEER_FLOW_HOME is overridden only when
# it is empty or container-prefixed — upstream's contract (locked by the
# support-bundle tests) is that an explicit .env DEER_FLOW_HOME wins over the
# inherited environment, so a deliberate host override from .env must survive.
if [ -z "$IN_DOCKER" ]; then
    # Convert Git Bash Unix path (/d/...) to Windows path (D:\...) for native
    # Windows programs (Python, uv) that consume these env vars.
    _win_root="$REPO_ROOT"
    case "$_win_root" in
        /?/*) _win_root="$(echo "${_win_root#/}" | cut -c1 | tr '[:lower:]' '[:upper:]'):${_win_root#/?}" ;;
    esac
    case "${DEER_FLOW_HOME:-}" in
        ""|/app/*|/data/*|/mnt/*) DEER_FLOW_HOME="$_win_root\\backend\\.deer-flow" ;;
    esac
    DEER_FLOW_CONFIG_PATH="$_win_root\\config.yaml"
    DEER_FLOW_EXTENSIONS_CONFIG_PATH="$_win_root\\extensions_config.json"
    DEER_FLOW_REPO_ROOT="$_win_root"
    DEER_FLOW_HOST_BASE_DIR="$_win_root\\backend\\.deer-flow"
    DEER_FLOW_HOST_SKILLS_PATH="$_win_root\\skills"
    unset DEER_FLOW_DOCKER_SOCKET

    # Replace Docker container hostnames with localhost (Gateway is local,
    # but databases/services still run in Docker with exposed ports).
    # postgres-ext:5432 → localhost:5432 (extensions DB, port mapped in docker-compose.extensions.yaml)
    EXTENSIONS_DB_HOST=localhost
    # RAGFlow is always accessed via localhost:9380 on the host
    RAGFLOW_BASE_URL="${RAGFLOW_BASE_URL:-http://localhost:9380}"
fi

# ── Argument parsing ─────────────────────────────────────────────────────────

DEV_MODE=true
DAEMON_MODE=false
SKIP_INSTALL=false
SKIP_FRONTEND_BUILD=false
ACTION="start"   # start | stop | restart

for arg in "$@"; do
    case "$arg" in
        --dev)     DEV_MODE=true ;;
        --prod)    DEV_MODE=false ;;
        --daemon)  DAEMON_MODE=true ;;
        --skip-install) SKIP_INSTALL=true ;;
        --skip-frontend-build) SKIP_FRONTEND_BUILD=true ;;
        --stop)    ACTION="stop" ;;
        --restart) ACTION="restart" ;;
        *)
            echo "Unknown argument: $arg"
            echo "Usage: $0 [--dev|--prod] [--daemon] [--skip-install] [--skip-frontend-build] [--stop|--restart]"
            exit 1
            ;;
    esac
done

# ── Stop helper ──────────────────────────────────────────────────────────────

# Every deer-flow worktree (the main checkout + each linked worktree) hardcodes
# the same dev ports (8001/3000/2026), so a service started from ANY of them
# must be reclaimable from here — otherwise `make stop`/`make dev` in this
# worktree can neither kill nor take over a port held by a sibling worktree.
# DEERFLOW_ROOTS is that set of roots; processes living outside all of them
# (e.g. an unrelated project on port 3000) are still never touched.
# Sorted most-specific-first (longest path first): a linked worktree lives
# under the main checkout, so both roots are substrings of its files — checking
# the deeper root first attributes a reclaimed port to the right worktree.
DEERFLOW_ROOTS="$(
    {
        printf '%s\n' "$REPO_ROOT"
        git -C "$REPO_ROOT" worktree list --porcelain 2>/dev/null |
            awk '/^worktree /{sub(/^worktree /, ""); print}'  # whole line: paths are unquoted and may contain spaces (upstream #5856)
    } | awk 'NF && !seen[$0]++ {print length($0)"\t"$0}' | sort -rn | sed 's/^[0-9]*\t//'
)"

# EAI-CUSTOM: upstream's `_is_deerflow_pid` (multi-root lsof walk + /proc
# DEERFLOW_DAEMON_ROOT probe) was simplified back to this single matcher when
# EAI dropped the pnpm.py/daemon-tag machinery; upgraded to walk DEERFLOW_ROOTS
# so upstream's whole-worktree port reclaim (#5856) still applies. Matches the
# root with a trailing slash OR as an exact open-path prefix (a process whose
# cwd IS the root has no trailing slash in lsof output), while a sibling dir
# like ".../deer-flow-notes" still never matches the ".../deer-flow" root.
_is_repo_pid() {
    local pid=$1 files root

    files=$(lsof -p "$pid" 2>/dev/null) || return 1
    while IFS= read -r root; do
        [ -n "$root" ] || continue
        case "$files" in
            *"$root"/*|*"$root") return 0 ;;
        esac
    done <<< "$DEERFLOW_ROOTS"
    return 1
}

_kill_repo_processes() {
    local pattern=$1
    local pid
    local pids=""

    while IFS= read -r pid; do
        if [ -n "$pid" ] && _is_repo_pid "$pid"; then
            case " $pids " in
                *" $pid "*) ;;
                *) pids="$pids $pid" ;;
            esac
        fi
    done < <(pgrep -f "$pattern" 2>/dev/null || true)

    if [ -n "$pids" ]; then
        kill $pids 2>/dev/null || true
    fi
}

_kill_repo_port() {
    local port=$1
    local pid
    local pids=""

    while IFS= read -r pid; do
        if [ -n "$pid" ] && _is_repo_pid "$pid"; then
            case " $pids " in
                *" $pid "*) ;;
                *) pids="$pids $pid" ;;
            esac
        fi
    done < <(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null || true)

    if [ -n "$pids" ]; then
        kill -9 $pids 2>/dev/null || true
    fi
}

_is_port_listening() {
    local port=$1

    if command -v lsof >/dev/null 2>&1; then
        if lsof -nP -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
            return 0
        fi
    fi

    if command -v ss >/dev/null 2>&1; then
        if ss -ltn "( sport = :$port )" 2>/dev/null | tail -n +2 | grep -q .; then
            return 0
        fi
    fi

    if command -v netstat >/dev/null 2>&1; then
        if netstat -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "(^|[.:])${port}$"; then
            return 0
        fi
    fi

    return 1
}

_is_repo_nginx_pid() {
    local pid=$1
    local command
    local args

    command=$(ps -p "$pid" -o comm= 2>/dev/null) || return 1
    case "$command" in
        nginx|*/nginx) ;;
        *) return 1 ;;
    esac

    args=$(ps -p "$pid" -o args= 2>/dev/null) || return 1
    case "$args" in
        *"$REPO_ROOT/docker/nginx/nginx.local.conf"*|*"$REPO_ROOT"*) return 0 ;;
    esac

    _is_repo_pid "$pid"
}

_kill_repo_nginx() {
    local pid
    local pids=""

    if [ -f "$REPO_ROOT/logs/nginx.pid" ]; then
        read -r pid < "$REPO_ROOT/logs/nginx.pid" || true
        if [ -n "$pid" ] && _is_repo_nginx_pid "$pid"; then
            pids="$pids $pid"
        fi
    fi

    while IFS= read -r pid; do
        if [ -n "$pid" ] && _is_repo_nginx_pid "$pid"; then
            case " $pids " in
                *" $pid "*) ;;
                *) pids="$pids $pid" ;;
            esac
        fi
    done < <(pgrep -f nginx 2>/dev/null || true)

    if [ -n "$pids" ]; then
        kill -9 $pids 2>/dev/null || true
    fi
}

stop_all() {
    echo "Stopping all services..."
    _kill_repo_processes "uvicorn app.gateway.app:app"
    _kill_repo_processes "next dev"
    _kill_repo_processes "next start"
    _kill_repo_processes "next-server"
    # -s quit finds the master through the config's pid directive. A BIND_HOST
    # copy rendered by nginx-local-conf.sh keeps the same one, and the tracked
    # config also works for --stop, which skips rendering.
    nginx -c "$REPO_ROOT/docker/nginx/nginx.local.conf" -p "$REPO_ROOT" -s quit 2>/dev/null || true
    sleep 1
    _kill_repo_nginx
    # Force-kill any survivors still holding the service ports
    _kill_repo_port 8001
    _kill_repo_port 3000
    bash ./scripts/cleanup-containers.sh deer-flow-sandbox 2>/dev/null || true
    echo "✓ All services stopped"
}

# Validate the reusable frontend build before any stop_all runs, so start and
# restart never tear down a healthy stack only to fail here. --stop is exempt.
if [ "$ACTION" != "stop" ] && ! $DEV_MODE && $SKIP_FRONTEND_BUILD; then
    if [ ! -f "$REPO_ROOT/frontend/.next/BUILD_ID" ]; then
        echo "✗ --skip-frontend-build requires an existing frontend build."
        echo "  Run 'make start' once (full build), or: cd frontend && pnpm run build"
        exit 1
    fi
fi

# Resolve the nginx config before any stop_all too: an invalid BIND_HOST must
# not tear down a running stack. Gateway and frontend always bind loopback;
# nginx is the only entry point, as in the Docker stack.
if [ "$ACTION" != "stop" ]; then
    # EAI-CUSTOM: default 60 (not upstream's 30) — Windows host cold start
    # (uv + first-request warmup) needs the longer allowance; overridable.
    GATEWAY_STARTUP_TIMEOUT="${DEER_FLOW_GATEWAY_STARTUP_TIMEOUT-60}"
    if [[ ! "$GATEWAY_STARTUP_TIMEOUT" =~ ^[0-9]+$ ]] || ! [ "$GATEWAY_STARTUP_TIMEOUT" -gt 0 ] 2>/dev/null; then
        echo "✗ DEER_FLOW_GATEWAY_STARTUP_TIMEOUT must be a positive integer (seconds)." >&2
        exit 1
    fi
    NGINX_CONF="$(bash "$REPO_ROOT/scripts/nginx-local-conf.sh")" || exit 1
fi

# ── Action routing ───────────────────────────────────────────────────────────

if [ "$ACTION" = "stop" ]; then
    stop_all
    exit 0
fi

# The Gateway starts in backend/. Check an explicit selector there, and use
# that same directory for extras detection so a checkout file cannot shadow it.
CONFIG_LOOKUP_DIR="$REPO_ROOT"
if [ -n "$DEER_FLOW_CONFIG_PATH" ]; then
    CONFIG_LOOKUP_DIR="$REPO_ROOT/backend"
    if ! (cd "$CONFIG_LOOKUP_DIR" && [ -f "$DEER_FLOW_CONFIG_PATH" ]); then
        echo "✗ No DeerFlow config file found at DEER_FLOW_CONFIG_PATH=$DEER_FLOW_CONFIG_PATH (checked from $CONFIG_LOOKUP_DIR)."
        exit 1
    fi
elif [ ! -f "${DEER_FLOW_PROJECT_ROOT:-$REPO_ROOT}/config.yaml" ] && \
     [ ! -f backend/config.yaml ] && [ ! -f config.yaml ]; then
    echo "✗ No DeerFlow config file found."
    echo "  Run 'make setup' (recommended) or 'make config' to generate config.yaml."
    exit 1
fi

ALREADY_STOPPED=false
if [ "$ACTION" = "restart" ]; then
    stop_all
    sleep 1
    ALREADY_STOPPED=true
fi

# Mode label for banner
if $DEV_MODE; then
    MODE_LABEL="DEV (Gateway runtime, hot-reload enabled)"
else
    MODE_LABEL="PROD (Gateway runtime, optimized)"
fi

if $DAEMON_MODE; then
    MODE_LABEL="$MODE_LABEL [daemon]"
fi

# Frontend command
if $DEV_MODE; then
    # EAI-CUSTOM: plain `pnpm run dev` (EAI dropped upstream's pnpm.py /
    # DEERFLOW_PNPM_PYTHON runner machinery); frontend/scripts/dev.mjs pins the
    # webpack bundler and already binds 127.0.0.1 by default on win32. The
    # explicit --hostname here is upstream #6587 (loopback-only local stack),
    # forwarded by dev.mjs as a passthrough.
    FRONTEND_CMD="pnpm run dev --hostname 127.0.0.1"
    if $SKIP_FRONTEND_BUILD; then
        echo "  Note: --skip-frontend-build is ignored in dev mode (next dev does not build)."
    fi
else
    if ! PYTHON_BIN="$(_pick_python)"; then
        echo "Python is required to generate BETTER_AUTH_SECRET."
        exit 1
    fi
    # EAI: secret via _pick_python (#5181 env-probe fix); upstream #6587 adds
    # --hostname 127.0.0.1 so `next start` (via run preview) binds loopback.
    # EAI keeps `run preview` (always rebuilds) over upstream's
    # --skip-frontend-build `run start` fast path.
    FRONTEND_CMD="env BETTER_AUTH_SECRET=$($PYTHON_BIN -c 'import secrets; print(secrets.token_hex(16))') pnpm run preview --hostname 127.0.0.1"
fi

# Runtime path defaults. Local `make dev` launches Gateway from `backend/`,
# so pin DeerFlow-owned state to the expected backend runtime directory and
# create it before uvicorn builds its reload exclude filter.
# EAI-CUSTOM (upstream-sync 2026-11-08): grafted from upstream, positioned
# immediately before the uvicorn-flags section like upstream's layout (the
# support-bundle tests slice this defaults block as one unit). The trailing pwd -P normalization is skipped when DEER_FLOW_HOME
# holds a Windows-style path set by the EAI host-override block above (native
# Python/uv consume it; MSYS normalization would rewrite D:\... to /d/...).
if [ -z "$DEER_FLOW_PROJECT_ROOT" ]; then
    export DEER_FLOW_PROJECT_ROOT="$REPO_ROOT"
fi

BACKEND_RUNTIME_HOME="$REPO_ROOT/backend/.deer-flow"
if [ -z "$DEER_FLOW_HOME" ]; then
    export DEER_FLOW_HOME="$BACKEND_RUNTIME_HOME"
fi

# `backend/sandbox` is excluded from uvicorn's reload watcher below. uvicorn only
# excludes an absolute path directly when it already exists as a directory;
# otherwise it globs the pattern, and Python 3.12's pathlib rejects absolute glob
# patterns with NotImplementedError, crashing `make dev` on a fresh checkout
# (#3459 / #3454). Creating it here keeps every absolute exclude on the is_dir path.
mkdir -p "$DEER_FLOW_HOME" "$BACKEND_RUNTIME_HOME" "$REPO_ROOT/backend/sandbox" 2>/dev/null || true
case "$DEER_FLOW_HOME" in
    [A-Za-z]:*) ;;  # Windows drive path: keep as-is (EAI host runs; note \\ in a case
                    # pattern escapes the glob, so match on the drive colon instead)
    *) DEER_FLOW_HOME="$(cd "$DEER_FLOW_HOME" 2>/dev/null && pwd -P)" ;;
esac
case "$BACKEND_RUNTIME_HOME" in
    [A-Za-z]:*) ;;
    *) BACKEND_RUNTIME_HOME="$(cd "$BACKEND_RUNTIME_HOME" 2>/dev/null && pwd -P)" ;;
esac
export DEER_FLOW_HOME

# Extra flags for uvicorn
if $DEV_MODE && ! $DAEMON_MODE; then
    GATEWAY_EXTRA_FLAGS="--reload --reload-include='*.yaml' --reload-include='.env' --reload-exclude='*.pyc' --reload-exclude='__pycache__' --reload-exclude='sandbox/' --reload-exclude='.deer-flow/'"
else
    GATEWAY_EXTRA_FLAGS=""
fi

# ── Stop existing services (skip if restart already did it) ──────────────────

if ! $ALREADY_STOPPED; then
    stop_all
    sleep 1
fi

bash "$REPO_ROOT/scripts/config-upgrade.sh"

# ── Install dependencies ────────────────────────────────────────────────────

# Resolve uv extras (postgres, etc.) from UV_EXTRAS or config.yaml so that
# `uv sync` does not wipe out optional dependencies on every restart. See
# scripts/detect_uv_extras.py and Issue #2754 for context. The detector
# whitelists extra names against `^[A-Za-z][A-Za-z0-9_-]*$`, so the unquoted
# splat below only sees valid uv argument tokens.
#
# Stderr is intentionally NOT redirected so the user sees:
#   - whitelist warnings (e.g. "ignoring invalid UV_EXTRAS entry ';'");
#   - detector crashes (e.g. unexpected Python error).
# If the detector fails, startup continues without extras.
UV_EXTRAS_FLAGS=""
# Resolve the probed Python before changing directories so a relative PATH
# entry still points to the executable we probed at the checkout root.
if DETECT_PYTHON="$(_pick_python)" && DETECT_PYTHON="$(command -v "$DETECT_PYTHON")"; then
    case "$DETECT_PYTHON" in
        /*|[A-Za-z]:/*) ;;
        */*) DETECT_PYTHON="$REPO_ROOT/$DETECT_PYTHON" ;;
    esac
    UV_EXTRAS_FLAGS=$(
        cd "$CONFIG_LOOKUP_DIR" && "$DETECT_PYTHON" "$REPO_ROOT/scripts/detect_uv_extras.py" || {
            echo "[serve.sh] detect_uv_extras.py failed (exit $?) — proceeding without extras" >&2
            echo ""
        }
    )
fi

if ! $SKIP_INSTALL; then
    echo "Syncing dependencies..."
    if [ -n "$UV_EXTRAS_FLAGS" ]; then
        echo "  • uv extras: $UV_EXTRAS_FLAGS"
    fi
    # `--all-packages` propagates extras into workspace members (deerflow-harness
    # in particular). Required for postgres extras — see PR #2584.
    # Intentionally unquoted to splat multiple `--extra X` pairs.
    (cd backend && uv sync --locked --quiet --all-packages $UV_EXTRAS_FLAGS) || { echo "✗ Backend dependency install failed"; exit 1; }
    (cd frontend && pnpm install --silent) || { echo "✗ Frontend dependency install failed"; exit 1; }
    echo "✓ Dependencies synced"
else
    echo "⏩ Skipping dependency install (--skip-install)"
fi

# ── Banner ───────────────────────────────────────────────────────────────────

echo ""
echo "=========================================="
echo "  Starting DeerFlow"
echo "=========================================="
echo ""
echo "  Mode: $MODE_LABEL"
if ! $DEV_MODE && $SKIP_FRONTEND_BUILD; then
    echo "  (frontend: reusing existing build)"
fi
echo ""
echo "  Services:"
echo "    Gateway     → localhost:8001  (REST API + agent runtime)"
echo "    Frontend    → localhost:3000  (Next.js)"
echo "    Nginx       → localhost:2026  (reverse proxy)"
echo ""

# ── Cleanup handler ──────────────────────────────────────────────────────────

cleanup() {
    local status="${1:-0}"
    trap - INT TERM
    echo ""
    stop_all
    exit "$status"
}

trap 'cleanup 130' INT
trap 'cleanup 143' TERM

# ── Helper: start a service ──────────────────────────────────────────────────

# run_service NAME COMMAND PORT TIMEOUT
# In daemon mode, wraps with nohup. Waits for port to be ready.
run_service() {
    local name="$1" cmd="$2" port="$3" timeout="$4"

    if _is_port_listening "$port"; then
        echo "✗ $name cannot start because port $port is already in use."
        echo "  If it belongs to this worktree, run 'make stop'; otherwise free the port manually."
        cleanup 1
    fi

    echo "Starting $name..."
    if $DAEMON_MODE; then
        nohup sh -c "$cmd" > /dev/null 2>&1 &
    else
        sh -c "$cmd" &
    fi

    bash ./scripts/wait-for-port.sh "$port" "$timeout" "$name" || {
        local logfile="logs/$(echo "$name" | tr '[:upper:]' '[:lower:]' | tr ' ' '-').log"
        echo "✗ $name failed to start."
        [ -f "$logfile" ] && tail -20 "$logfile"
        if [ "$name" = "Gateway" ]; then
            echo "  Check logs/gateway.log for startup errors. If Gateway is still initializing,"
            echo "  increase DEER_FLOW_GATEWAY_STARTUP_TIMEOUT (seconds; current: $GATEWAY_STARTUP_TIMEOUT)."
        fi
        cleanup 1
    }
    echo "✓ $name started on localhost:$port"
}

# ── Start services ───────────────────────────────────────────────────────────

mkdir -p logs
mkdir -p temp/client_body_temp temp/proxy_temp temp/fastcgi_temp temp/uwsgi_temp temp/scgi_temp

# 1. Gateway API
# --host 127.0.0.1: upstream #6587 loopback-only local stack (nginx is the
# sole entry point). Startup timeout: upstream's GATEWAY_STARTUP_TIMEOUT
# knob with EAI-CUSTOM default 60 (Windows cold-start allowance; upstream
# ships 30) — see the override block above.
run_service "Gateway" \
    "cd backend && PYTHONPATH=. uv run --no-sync uvicorn app.gateway.app:app --host 127.0.0.1 --port 8001 $GATEWAY_EXTRA_FLAGS > ../logs/gateway.log 2>&1" \
    8001 "$GATEWAY_STARTUP_TIMEOUT"  # EAI-CUSTOM: default 60 kept (Windows cold start; was hard-coded 60 pre-sync)

# 2. Frontend
run_service "Frontend" \
    "cd frontend && $FRONTEND_CMD > ../logs/frontend.log 2>&1" \
    3000 300

# 3. Nginx
run_service "Nginx" \
    "nginx -g 'daemon off;' -c '$NGINX_CONF' -p '$REPO_ROOT' > logs/nginx.log 2>&1" \
    2026 10

# ── Ready ────────────────────────────────────────────────────────────────────

echo ""
echo "=========================================="
echo "  ✓ DeerFlow is running!  [$MODE_LABEL]"
echo "=========================================="
echo ""
echo "  🌐 http://localhost:2026"
if [ "${BIND_HOST:-127.0.0.1}" != "127.0.0.1" ]; then
    echo "  ⚠ Nginx also accepts connections on BIND_HOST=$BIND_HOST."
    echo "    Complete first-run setup at /setup before other machines can reach it."
fi
echo ""
echo "  Routing: Frontend → Nginx → Gateway"
echo "  API:     /api/langgraph/*  →  Gateway agent runtime"
echo "           /api/*              →  Gateway REST API (8001)"
echo ""
echo "  📋 Logs: logs/{gateway,frontend,nginx}.log"
echo ""

if $DAEMON_MODE; then
    echo "  🛑 Stop: make stop"
    # Detach — trap is no longer needed
    trap - INT TERM
else
    echo "  Press Ctrl+C to stop all services"
    wait
fi
