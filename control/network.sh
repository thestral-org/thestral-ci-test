#!/bin/sh
# This guest has exactly one isolated TAP peer. No default route or DNS.
set -eu
/bin/busybox ip link set eth0 up
/bin/busybox ip addr add 192.0.2.10/32 dev eth0
/bin/busybox ip route add 192.0.2.1/32 dev eth0
/network-probe on
# Retire the in-guest host restriction and repeat in a fresh process
# without the Landlock port grant or seccomp protocol restriction.
/bin/busybox ip route add 192.0.2.2/32 dev eth0
/network-probe off
/bin/busybox ip link set eth0 down
echo CIE_NETWORK_OK
