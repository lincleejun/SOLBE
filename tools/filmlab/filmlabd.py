#!/usr/bin/env python3
"""filmlabd: the filmlab daemon. A photo library and film darkroom behind a local JSON API.

    python3 tools/filmlab/filmlabd.py [--port 8795]        (or: tools/filmlab/filmlab daemon start)

It owns the library, renders through solbe-film and runs the AI jobs. Clients are separate: the web page in
web/, the `filmlab` command line, and anything else that speaks the API (GET /api/describe lists it,
GET /api/events streams changes). Data: ~/Library/Application Support/filmlab/filmlab.db. Originals are
referenced where they are and never written to. Previews are a cache in ~/.cache/filmlab.
This file is only the entry point; the code is in lab/ next to it.
"""
from lab.server import main

if __name__ == '__main__': main(__doc__)
