#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9>/tmp/mac-bot-hosting-deploy.lock
flock -n 9 || { echo "Another deployment is already running"; exit 0; }

REPO_URL=${DEPLOY_REPO_URL:?DEPLOY_REPO_URL is required}
BRANCH=${DEPLOY_BRANCH:-main}

git config --global --add safe.directory "$(pwd -P)" >/dev/null 2>&1 || true
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git init
fi
if ! git remote get-url origin >/dev/null 2>&1; then
  git remote add origin "$REPO_URL"
else
  git remote set-url origin "$REPO_URL"
fi

git fetch --prune origin "$BRANCH"
git checkout -B "$BRANCH" "origin/$BRANCH"
git reset --hard "origin/$BRANCH"

docker build -t gunjon/runner-python:latest runners/python
docker build -t gunjon/runner-node:latest runners/node
docker compose -p gunjon up -d --build
echo "Deployment complete: $(git rev-parse --short HEAD)"
