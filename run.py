"""
Execution entry point for EPICS SIS application.
Allows running: python run.py or python app.py
"""
import os
from app import app

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "True").lower() in ("true", "1", "t")
    print("\n==================================================================")
    print(" MITS SIS - Student Information System (Executive OS v2.4)")
    print(f" Running at: http://localhost:{port}")
    print(f" Local Network: http://127.0.0.1:{port}")
    print("==================================================================\n")
    app.run(host="0.0.0.0", port=port, debug=debug)
