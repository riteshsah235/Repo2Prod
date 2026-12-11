"""Create the demo repositories used by the UI tests and offline demos.

    uv run python scripts/make_demo_repos.py [target-dir]   # default /tmp/demo-repos

Run the API with ALLOW_LOCAL_REPOS=true, then paste the printed paths into the form.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.sample_repos import (
    make_go_repo,
    make_haskell_repo,
    make_java_repo,
    make_messy_repo,
    make_mixed_repo,
    make_node_service_repo,
    make_php_repo,
    make_ruby_repo,
    make_rust_repo,
    make_static_site_repo,
    make_ts_repo,
)

DEMOS = {
    "hackathon-sentiment": make_messy_repo,  # Python + Jupyter
    "shop-pricing-ts": make_ts_repo,  # TypeScript library
    "notes-api-node": make_node_service_repo,  # existing Node.js server
    "textkit-go": make_go_repo,  # Go module
    "geometry-java": make_java_repo,  # plain Java sources
    "mixed-stack": make_mixed_repo,  # Python api/ + TypeScript web/
    "stats-rust": make_rust_repo,  # Rust library crate
    "pricing-ruby": make_ruby_repo,  # plain Ruby functions
    "geometry-php": make_php_repo,  # typed PHP functions
    "landing-site": make_static_site_repo,  # static HTML/CSS
    "hello-haskell": make_haskell_repo,  # no adapter: starter Dockerfile + report
}


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "demo-repos"
    for name, build in DEMOS.items():
        print(build(target / name))


if __name__ == "__main__":
    main()
