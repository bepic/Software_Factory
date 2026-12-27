#!/bin/sh
# Closes private networks to the agents' user, which includes the computer this runs
# on. The ledger stays open to it, and so does the internet.
set -eu

databases=$(getent ahostsv4 ledger test-ledger | awk '{print $1}' | sort -u | paste -sd,)

nft --file - <<RULES
table inet agents
delete table inet agents
table inet agents {
    chain output {
        type filter hook output priority filter; policy accept;
        meta skuid != $(id -u agent) accept
        oifname "lo" accept
        ip daddr { $databases } tcp dport 5432 accept
        # Private, link-local, and the ranges that Tailscale and OrbStack use.
        ip daddr {
            10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16,
            172.16.0.0/12, 192.168.0.0/16, 198.18.0.0/15
        } reject with icmpx admin-prohibited
        ip6 daddr { fc00::/7, fe80::/10 } reject with icmpx admin-prohibited
    }
}
RULES
