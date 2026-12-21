"""Start the Exposure service: PORT (default 8080), DATA_DIR (default /data)."""
import os
import sys

from .server import serve
from .service import Service
from .store import Store


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    data = os.environ.get("DATA_DIR", "/data")
    sys.setrecursionlimit(10000)
    serve(Service(Store(data)), port)


if __name__ == "__main__":
    main()
