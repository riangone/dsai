#!/bin/bash
# Stop dsai service

echo "Stopping dsai service..."
sudo systemctl stop dsai

echo ""
echo "Service status:"
sudo systemctl status dsai --no-pager
