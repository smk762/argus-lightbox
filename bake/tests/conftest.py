from __future__ import annotations

import os

from hypothesis import settings

# Property tests (hypothesis): CI runs a fixed set of examples, so a red run is the same run on a re-try and a
# green one doesn't hide a flake behind luck; a local run explores new ones. HYPOTHESIS_PROFILE=deep hunts
# (thousands of examples per test) after a change to the code a property covers.
settings.register_profile("ci", derandomize=True, deadline=None, print_blob=True, database=None)
settings.register_profile("dev", deadline=None)
settings.register_profile("deep", deadline=None, max_examples=3000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE") or ("ci" if os.environ.get("CI") else "dev"))
