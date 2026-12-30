#!/bin/sh
# Starts a factory command. The commands that need the code get a fresh copy first.
set -eu
umask 022

case "${1:-}" in
run | plan | check-examples | check-wall) /opt/factory/close_network.sh ;;
esac

case "${1:-}" in
check-wall) exec python3 /opt/factory/check_wall.py ;;
run | plan | check-examples)
    repository=/work/repository
    if [ ! -d "$repository/.git" ]; then
        git clone --quiet "$FACTORY_REPOSITORY" "$repository"
    fi
    # A git that was stopped leaves its locks behind. A git at work holds one only for
    # moments, and could belong to a planner in another container.
    find "$repository/.git" -name "*.lock" -mmin +2 -delete
    git -C "$repository" fetch --quiet origin main
    # Detached, so that no branch here can fall behind the one on GitHub.
    git -C "$repository" checkout --quiet --force --detach origin/main
    ;;
esac
exec factory "$@"
