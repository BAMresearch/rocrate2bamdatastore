"""The pure, network-free planning layer: crate → serialisable ``UploadPlan`` → text/JSON.

``spec`` holds the plan dataclasses and ``check_integrity``; ``naming`` mints deterministic openBIS
codes; ``planner`` builds the plan (holding the SHA-256 dedup registry); ``render`` prints it.
"""

import typing
