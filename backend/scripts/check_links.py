"""Check that every resource link in the catalog opens. Run before changing links."""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import yaml

CATALOG = Path(__file__).parent.parent / "catalog" / "skills.yaml"


def main() -> int:
    skills = yaml.safe_load(CATALOG.read_text())["skills"]
    urls = sorted({r["url"] for s in skills for r in [*s["resources"], s["easier"]]})
    # Some sites refuse unknown clients, so 403 and 429 are reported but do not fail the check.
    headers = {"User-Agent": "Mozilla/5.0 (compatible; link-check)"}
    bad = 0
    with httpx.Client(follow_redirects=True, timeout=15, headers=headers) as client:

        def check(url: str) -> tuple[str, str]:
            try:
                return url, str(client.get(url).status_code)
            except httpx.HTTPError as exc:
                return url, type(exc).__name__

        with ThreadPoolExecutor(24) as pool:
            for url, result in pool.map(check, urls):
                if result != "200":
                    blocked = result in ("403", "429")
                    bad += not blocked
                    print(f"{'blocked' if blocked else 'BROKEN'}  {result}  {url}")
    print(f"{len(urls)} links checked, {bad} broken")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
