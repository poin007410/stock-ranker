#!/bin/bash
cd "$(dirname "$0")"
python3 run.py kr --demo
echo
read -p "엔터를 누르면 창이 닫힙니다..."
