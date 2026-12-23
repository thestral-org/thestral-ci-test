#!/bin/sh
# This worker accepts only the base-owned size check. The proposed policy
# may tighten its byte budget and supply different inputs for the canaries.
set -eu
base=${0%/*}
suite=ci/checks/suite
for path in ci/cie.toml ci/policy.toml ci/hosts.toml ci/roles.toml "$suite/test.toml"; do
    cmp "$base/$path" "$path"
done
for kind in reference equivalent faulty; do
    path="$suite/canary/$kind/expect.toml"
    cmp "$base/$path" "$path"
done
# The only difference allowed in the budget file is the size limit.
budget=ci/budgets.toml
[ "$(awk '/^value = / {next} {print}' "$base/$budget")" = "$(awk '/^value = / {next} {print}' "$budget")" ]
result=
for policy in base proposed; do
    root=.
    if [ "$policy" = base ]; then root="$base"; fi
    limit=$(awk -F '"' '/^value = "[0-9]+"$/ {print $2}' "$root/$budget")
    case "$policy:$limit" in base:12|proposed:8) ;; *) exit 1 ;; esac
    for kind in tree reference equivalent faulty; do
        # Both policies judge the same proposed source. Each policy uses
        # the actual frozen files from its own three canary directories.
        dir=.
        if [ "$kind" != tree ]; then dir="$root/$suite/canary/$kind/files"; fi
        wc_output=$(cd "$dir" && wc -c src/input)
        bytes=$(printf '%s\n' "$wc_output" | awk '{print $1}')
        decision=pass
        if [ "$bytes" -gt "$limit" ]; then decision=fail; fi
        result="$result $policy/$kind/$limit/$bytes/$decision"
    done
done
printf 'CIE_CANDIDATE%s\n' "$result"
