from pathlib import Path
import os
import sys,shutil
import server
from threading import Timer
from werkzeug.serving import make_server
base=Path("runs/feedback_review/mention2")
base.mkdir(exist_ok=True,parents=True)
src=(Path("runs/rooms") / (os.environ["JNIT_REPLAY_ROOM"] + ".json"))
shutil.copyfile(src,base/src.name)
http=make_server("127.0.0.1",8017,server.create_app(archive_dir=base),threaded=True)
stop=Timer(480,http.shutdown)
stop.daemon=True
stop.start()
http.serve_forever()
