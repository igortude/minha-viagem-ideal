#!/usr/bin/env bash
# Inicia o app e abre no navegador.
cd "$(dirname "$0")" || exit 1
exec python3 run.py "$@"
