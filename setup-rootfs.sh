#!/bin/bash
# setup-rootfs.sh - downloads the Alpine mini root filesystem into ./rootfs
set -e

BASE="https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/x86_64"
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOTFS="$DIR/rootfs"

# Find the newest alpine-minirootfs file name in the download directory listing
FILE=$(curl -fsSL "$BASE/" | grep -o 'alpine-minirootfs-[0-9.]*-x86_64\.tar\.gz' | sort -uV | tail -1)

if [ -z "$FILE" ]; then
    echo "Error: could not find the Alpine rootfs file name"
    exit 1
fi

echo "Downloading $FILE ..."
curl -fsSL -o "/tmp/$FILE" "$BASE/$FILE"

# Extract as root so file owners and permissions are kept correctly
sudo rm -rf "$ROOTFS"
sudo mkdir -p "$ROOTFS"
sudo tar -xzf "/tmp/$FILE" -C "$ROOTFS"

# Copy DNS settings so the container can reach the internet
sudo cp /etc/resolv.conf "$ROOTFS/etc/resolv.conf"

echo "Done. Root filesystem is ready at: $ROOTFS"
