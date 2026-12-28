#!/bin/sh
cd "$(dirname "$0")" || exit 1
for py in python3.12 python3.13 python3.14 python3.15 python3; do
  command -v "$py" >/dev/null 2>&1 && exec "$py" install.py "$@"
done
echo "Python 3.12 or newer is required: https://www.python.org/downloads/"
exit 1
