"""Create the two demo repositories used by the UI tests and offline demos.

    uv run python scripts/make_demo_repos.py [target-dir]   # default /tmp/demo-repos

Run the API with ALLOW_LOCAL_REPOS=true, then paste the printed paths into the form.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.sample_repos import make_js_repo, make_messy_repo


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "demo-repos"
    py = make_messy_repo(target / "hackathon-sentiment")
    js = make_js_repo(target / "express-app")
    print(py)
    print(js)


if __name__ == "__main__":
    main()
