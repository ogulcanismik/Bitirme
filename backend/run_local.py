"""
run_local.py
------------
Yerel test sunucusu. backend/ klasorunden:

  python run_local.py

Panel: http://127.0.0.1:8000/
Sahte uc node (baska terminal): python simulate_nodes.py

Redis 6379 kapaliysa bellek ici TTL penceresi acilir.
"""

import uvicorn


def main() -> None:
    """0.0.0.0:8000. localhost ve 127.0.0.1 ikisi de acilir."""

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
