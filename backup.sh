#!/bin/sh
set -e
cd "$(dirname "$0")"
mkdir -p backups
sudo docker compose exec -T db pg_dump -U postgres postgres > backups/ledger-$(date +%F).sql
