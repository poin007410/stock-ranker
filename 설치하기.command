#!/bin/bash
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt || python3 -m pip install --user -r requirements.txt
echo
read -p "엔터를 누르면 창이 닫힙니다..."
