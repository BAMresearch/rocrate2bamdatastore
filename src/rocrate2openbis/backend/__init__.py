"""The backend seam: pybis vs. in-memory-fake behind one ``Backend`` Protocol.

`base` defines the Protocol; `fake_backend` is the in-memory implementation the whole test suite
runs against; `pybis_backend` is the only module that imports ``pybis``. The executor talks to a
`Backend` and never knows which one it holds, so the offline suite needs no server (§10).
"""

import typing
