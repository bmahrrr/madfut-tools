#!/usr/bin/env bash
"$@" && exit 0
echo "::warning::'$*' failed, trying once more in 30 s"
sleep 30
"$@"
