"""The update check's schedule: the interval default and its bounds.

One source for the product's answer. The user row carries the default, the
settings schema carries the bounds, and the settings service's carried-null
reset carries the default again — all three read these names instead of their
own literals. The web mirrors them (a capability never imports the kernel's
Python) and pins the mirror against the committed API document in
``UpdatesSection.contract.test.ts``.

The migration keeps its literal ``"7"``: it is the history of the column as it
was added, not a live default. The models-vs-history gate compares the model's
rendered ``server_default`` with that literal, and both stay ``"7"``.
"""

UPDATE_CHECK_INTERVAL_DEFAULT = 7
UPDATE_CHECK_INTERVAL_MIN = 1
UPDATE_CHECK_INTERVAL_MAX = 365
