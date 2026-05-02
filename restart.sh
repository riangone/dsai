#!/bin/bash
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd $DIR
echo "Stopping dsai service..."
sudo systemctl stop dsai
echo "Cleaning python cache..."
find . -type d -name "__pycache__" -exec rm -rf {} +
echo "Reloading daemon and starting service..."
sudo systemctl daemon-reload
sudo systemctl restart dsai
echo "Reloading Caddy..."
sudo systemctl reload caddy
echo "Service status:"
sudo systemctl status dsai --no-pager
