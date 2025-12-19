# main.py
# Tie everything together

from voice_interface import VoiceInterface
from navigation import Navigation
from gps import GPS
from vision import Vision
from sos import SOS

class NavARNApp:
    def __init__(self):
        self.voice_interface = VoiceInterface()
        self.navigation = Navigation()
        self.gps = GPS()
        self.vision = Vision()
        self.sos = SOS()

    def run(self):
        # Placeholder for main loop
        pass


if __name__ == '__main__':
    app = NavARNApp()
    app.run()
