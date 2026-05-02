#!/bin/bash
# Start dsai service

echo "Starting dsai service..."
sudo systemctl start dsai

echo ""
echo "Service status:"
sudo systemctl status dsai --no-pager
