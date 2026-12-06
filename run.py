"""Start the app:  python run.py   then open http://127.0.0.1:5000"""
from server import create_app

app = create_app()

if __name__ == "__main__":
    # 127.0.0.1 = only this PC can open it (nothing is exposed to the network)
    app.run(host="127.0.0.1", port=5000, debug=True)
