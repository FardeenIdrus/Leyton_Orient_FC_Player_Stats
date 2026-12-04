#!/usr/bin/env bash
#
# scripts/deploy.sh — pull the latest code onto THE SERVER and restart into it.
#
# WHY THIS EXISTS: nothing reaches the server automatically. The weekly cron
# (scripts/weekly_refresh.sh) runs the PIPELINE; it never runs `git pull`. So code pushed to
# GitHub sits there until a human deploys it.
#
# AND WHY IT IS A SCRIPT RATHER THAN A REMEMBERED COMMAND: `git pull` alone changes nothing
# that is running. The image bakes the source in at build time, so without `--build` the
# containers keep serving the OLD code while `git log` on the server shows the new commit --
# a silent, convincing mismatch. (The same class of trap cost an hour on 2026-09-11, when a
# changed module sat on disk while the running process held the previous version in
# sys.modules.) This script always rebuilds.
#
# Run ON THE SERVER:  /opt/lofc/scripts/deploy.sh
#   --force   rebuild and switch even when the site already runs the latest commit.
#             Without it, a run stops at once when the site already runs the latest commit
#             (owner 2026-11-23: an accidental re-run took ~10 minutes for nothing).
#
# "Already runs" = the commit in .deployed_commit, written only after a deploy finished in
# full. Not "git pull found nothing": the code on disk can be current while the site is not
# (owner 2026-11-23, N20 -- the chart fix sat on disk unbuilt).
#
# Exit codes: 0 deployed (or already current), 1 something failed or another deploy is running
# -- read the output.

set -euo pipefail

FORCE=0
for arg in "$@"; do
    [ "$arg" = "--force" ] && FORCE=1
done

REPO_ROOT="${LOFC_REPO_ROOT:-/opt/lofc}"
COMPOSE_FILE="${LOFC_COMPOSE_FILE:-$REPO_ROOT/docker-compose.prod.yml}"
cd "$REPO_ROOT"

say() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

# One deploy at a time (owner 2026-12-04: it was started twice a few seconds apart; both would
# pull, build and switch the web containers at once). The lock is held on fd 9 until this
# script ends -- also across the re-run below, which inherits fd 9 (LOFC_DEPLOY_LOCKED) -- and
# the kernel frees it if the script dies. flock is on the server (Linux); a Mac has none.
LOCK="${LOFC_DEPLOY_LOCK:-/tmp/lofc_deploy.lock}"
if [ -z "${LOFC_DEPLOY_LOCKED:-}" ]; then
    if command -v flock >/dev/null 2>&1; then
        exec 9>"$LOCK"
        if ! flock -n 9; then
            say "another deploy is already running -- this one stops. Wait for it: tail -f /tmp/deploy.log"
            exit 1
        fi
        export LOFC_DEPLOY_LOCKED=1
    else
        say "flock not found -- running without the one-deploy-at-a-time lock"
    fi
fi

before=$(git rev-parse --short HEAD)
say "current: $before"

say "pulling..."
git pull --ff-only

after=$(git rev-parse --short HEAD)
if [ "$before" != "$after" ]; then
    say "updated: $before -> $after"
    git --no-pager log --oneline "$before..$after"
fi

# A running bash script keeps reading the file it started with, even after `git pull` replaces
# it -- so a pull that changed THIS script would otherwise finish with the old steps (2026-11-10:
# that started Caddy without its upstream file and took every domain down). Re-run the new
# version once; the guard stops a loop.
if [ -z "${LOFC_DEPLOY_REEXEC:-}" ] && ! git diff --quiet "$before" "$after" -- scripts/deploy.sh; then
    say "deploy.sh itself changed -- restarting with the new version"
    LOFC_DEPLOY_REEXEC=1 exec "$REPO_ROOT/scripts/deploy.sh" "$@"
fi

# Stop at once only when the site already runs this commit (checked after the re-run above,
# so a re-run of a changed deploy.sh still builds).
STATE="$REPO_ROOT/.deployed_commit"
deployed=$(cat "$STATE" 2>/dev/null || true)
if [ "$deployed" = "$after" ]; then
    if [ "$FORCE" != 1 ]; then
        say "the site already runs $after -- nothing new to deploy. (To rebuild anyway: $0 --force)"
        exit 0
    fi
    say "the site already runs $after -- rebuilding anyway (--force)"
else
    say "the site runs ${deployed:-an unrecorded commit}; deploying $after"
fi

# Build FIRST, restart second: the web containers are switched separately below, so a plain
# `up -d --build` (which would recreate the serving web container cold) is never used.
say "building images..."
docker compose -f "$COMPOSE_FILE" build

# Caddy imports caddy/web_upstream.caddy (web_switch.sh writes it); a fresh server starts on
# web-blue. The old Streamlit dashboard was retired on 2026-11-23 (owner).
mkdir -p caddy
[ -f caddy/web_upstream.caddy ] || echo "reverse_proxy web-blue:8600" > caddy/web_upstream.caddy

say "restarting the database, pipeline helper and Caddy..."
docker compose -f "$COMPOSE_FILE" up -d db app caddy

# Migrations are idempotent and the pipeline applies them too, but running them here means a
# schema change is live the moment the code that needs it is -- not at 04:15 on Monday.
say "applying migrations..."
docker compose -f "$COMPOSE_FILE" exec -T app alembic upgrade head

# The new web front end: start the idle colour from the new image, switch Caddy to it once its
# warm-up is done, then stop the old one (scripts/web_switch.sh). If it fails, the old web
# container keeps serving and the deploy reports failure.
say "switching the web front end (waits for the new container's warm-up)..."
LOFC_REPO_ROOT="$REPO_ROOT" LOFC_COMPOSE_FILE="$COMPOSE_FILE" "$REPO_ROOT/scripts/web_switch.sh"

say "container status:"
docker compose -f "$COMPOSE_FILE" ps

echo "$after" > "$STATE"
say "deployed at $after"
