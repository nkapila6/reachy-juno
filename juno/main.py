# Entry point: start the robot, the brain and the phone page, then wait for Ctrl+C.
import logging
import os
import signal
import socket
import threading
import time

from juno import config, control
from juno.agent import Agent
from juno.audio import Audio
from juno.motion import Motion
from juno.tools import browser

log = logging.getLogger("juno")


def lan_ip():
    # a UDP "connect" sends nothing, it just makes the OS pick the wifi address
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except OSError:
            return "localhost"


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpx2", "openai", "primp", "ddgs", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    audio, motion, agent = Audio(), Motion(), None
    try:
        audio.start()            # starts the robot daemon, wakes it, opens mic and speaker
        motion.start()           # 50Hz head and antenna loop
        browser.connect()        # visible Chrome via PinchTab; if it's missing Juno still runs, tools just error
        agent = Agent(audio, motion)  # pre-generates the fillers, takes a few seconds
        control.serve(agent)
        threading.Thread(target=agent.run, daemon=True).start()
        audio.listen(agent.on_frame)  # last, so no frame arrives before the agent is ready
        log.info("Juno is up. Phone: http://%s:%d/?key=...", lan_ip(), config.CONTROL_PORT)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("shutting down")
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C arrives twice through uv; let cleanup finish
        if agent:
            agent.mute(True)  # stop listening and talking right away
            agent.shush()
        cleanup = threading.Thread(target=lambda: (motion.stop(), audio.stop()), daemon=True)
        cleanup.start()
        cleanup.join(timeout=6)  # closing the robot's audio can hang; don't wait forever
        os._exit(0)  # the SDK's audio threads would otherwise keep the process alive


if __name__ == "__main__":
    main()
