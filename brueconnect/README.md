# Brue Connect

The broker kit the LSE Terminal reaches every broker through: one adapter
program per broker (`adapters/`), spoken to over one protocol (`protocol.py`),
started and supervised by `client.py`, listed by `registry.py`, checked by
`conformance/`. `templates/my_broker_adapter.py` is the starter for a broker
of your own. Standard library only.

This folder is Brue Connect 0.0.2 as published in
https://github.com/londonstrategicedge/brue (commit 72232cb) and inside the
`brue-language` 0.0.2 distribution on PyPI, file for file, without its
`runner/` folder. That was the strategy runner, which ran a Brue script
against a broker and was the kit's one file that needed the Brue language;
the terminal does not run Brue.

It ships inside the terminal's own package and installers. An adapter you
write imports it as `brueconnect`.
