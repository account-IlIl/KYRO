#!/bin/sh
cd "$(dirname "$0")"
python3 -m pip install --quiet customtkinter
python3 kyro.py
