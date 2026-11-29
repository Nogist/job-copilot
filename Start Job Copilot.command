#!/bin/bash
# Double-click to start Job Copilot.
cd "$(dirname "$0")" && ./jc start
echo; read -n 1 -s -r -p "Press any key to close this window."
