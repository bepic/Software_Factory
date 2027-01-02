#!/bin/sh
# Starts a factory command. Before the ones that start agents, it closes to the agents
# what they must not reach.
set -eu
umask 022

case "${1:-}" in
run | plan | check-examples | check-wall)
    /opt/factory/close_network.sh
    # A page from an older version still has the rights it had then.
    chown root:page /page
    chmod 750 /page
    ;;
esac

[ "${1:-}" != check-wall ] || exec python3 /opt/factory/check_wall.py
exec factory "$@"
