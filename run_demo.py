"""One command demo: starts the web server AND the IoT/GPS simulator.

    python run_demo.py            # then open http://127.0.0.1:5000
    python run_demo.py --reset    # wipe the database and re-seed demo data first
"""
import os
import subprocess
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
if "--reset" in sys.argv:
    for f in os.listdir(here):
        if f.startswith("wastegrid.db"):
            os.remove(os.path.join(here, f))
    print("database reset")
server = subprocess.Popen([sys.executable, "app.py"], cwd=here)
time.sleep(2.5)
sim = subprocess.Popen([sys.executable, "simulator.py"], cwd=here)
print("\nOpen http://127.0.0.1:5000  -  Ctrl+C to stop both.\n")
try:
    server.wait()
except KeyboardInterrupt:
    pass
finally:
    for p in (sim, server):
        p.terminate()
