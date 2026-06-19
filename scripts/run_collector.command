#!/bin/zsh
cd "/Volumes/Bob/www/ghostfrog-betfair" || exit 1
export BETFAIR_COLLECTION_INTERVAL_SECONDS="${BETFAIR_COLLECTION_INTERVAL_SECONDS:-60}"
exec .venv/bin/python -m exchange_radar.cli collect-loop
