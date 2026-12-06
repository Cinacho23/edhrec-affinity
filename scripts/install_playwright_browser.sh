#!/usr/bin/env bash
set -euo pipefail

browser="${1:?Provide the Playwright browser name}"
for attempt in 1 2 3; do
    if timeout --kill-after=15s 4m python -m playwright install --with-deps "$browser"; then
        exit 0
    fi
    if [[ "$attempt" -lt 3 ]]; then
        echo "::warning::Playwright ${browser} installation failed on attempt ${attempt}; retrying on this runner."
        sleep "$((attempt * 10))"
    fi
done
echo "::error::Playwright ${browser} installation failed after three attempts."
exit 1
