#!/usr/bin/env bash
# Run a build command; if it fails (a crash, a network blip), wait 30 s and run it once more. The job only fails, and
# the owner is alerted, when the second try fails too.
"$@" && exit 0
echo "::warning::'$*' failed, trying once more in 30 s"
sleep 30
"$@"
