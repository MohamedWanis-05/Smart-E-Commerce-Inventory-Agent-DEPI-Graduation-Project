"""Run one customer message against the configured catalog."""

import argparse
import json

from .sales import create_sales_agent


def main():
    from ..core.config import get_settings
    get_settings()   # load .env
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message")
    args = parser.parse_args()
    response = create_sales_agent().invoke({"message": args.message})
    print(json.dumps(response, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
