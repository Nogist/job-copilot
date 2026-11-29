#!/bin/bash
# Double-click to stop Job Copilot.
cd "$(dirname "$0")" && ./jc stop
echo; read -n 1 -s -r -p "Press any key to close this window."
