import os

from backend import create_app

app = create_app()

if __name__ == "__main__":
    # 127.0.0.1 keeps it on this computer. Set HOST=0.0.0.0 to open it from a phone on the same Wi-Fi.
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5000")), debug=False)