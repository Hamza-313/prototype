"""Entry point for DataDoctor PK.

Run locally with:
    python run.py
Then open http://127.0.0.1:5000 in your browser.
"""

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
