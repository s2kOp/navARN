import os
import re
import shutil
import subprocess
import tempfile

import pygame
import speech_recognition as sr
from dotenv import load_dotenv

from navigation import Navigation

load_dotenv()


class VoiceAssistant:
    def __init__(self) -> None:
        self.recognizer = sr.Recognizer()
        self.destination = ""
        self.start_location = ""
        self.emergency_contact = ""
        self.language = "en"
        self.current_route = None

        pygame.mixer.init()

        self.navigator = Navigation()

        self.piper_model_path = os.getenv("PIPER_MODEL_PATH")
        self.piper_binary = os.getenv("PIPER_BIN", "piper")
        self.piper_speaker = os.getenv("PIPER_SPEAKER")
        self.piper_length_scale = float(os.getenv("PIPER_LENGTH_SCALE", 1.0))
        self.piper_enabled = (
            bool(self.piper_model_path)
            and os.path.exists(self.piper_model_path)
            and shutil.which(self.piper_binary)
        )

        if self.piper_enabled:
            print(
                f"Piper TTS enabled (model: {os.path.basename(self.piper_model_path)})"
            )
        else:
            raise ValueError(
                "Piper TTS disabled. Set PIPER_MODEL_PATH and ensure Piper binary exists."
            )

        self.recognizer.energy_threshold = 3000
        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.pause_threshold = 0.6

    @staticmethod
    def _spell_digits(digits: str) -> str:
        digit_words = {
            "0": "zero",
            "1": "one",
            "2": "two",
            "3": "three",
            "4": "four",
            "5": "five",
            "6": "six",
            "7": "seven",
            "8": "eight",
            "9": "nine",
        }
        return " ".join(digit_words.get(ch, ch) for ch in digits)

    @staticmethod
    def _extract_correction_text(response: str) -> str | None:
        if not response:
            return None
        cleaned = response.strip()
        lower = cleaned.lower()
        negatives = [
            "no",
            "nope",
            "nah",
            "not",
            "wrong",
            "incorrect",
            "that's wrong",
        ]
        for marker in negatives:
            if lower.startswith(marker):
                remainder = cleaned[len(marker):].lstrip(" ,.:;-")
                return remainder or None
        return None

    def speak(self, text: str, lang: str | None = None) -> None:
        if not text:
            return

        self._speak_with_piper(text)

    def _deliver_route_summary(self, route: dict) -> None:
        summary = route.get("summary", {})
        distance_km = summary.get("distance_m", 0.0) / 1000
        duration_min = summary.get("duration_s", 0.0) / 60
        self.speak(
            f"The walk is about {distance_km:.1f} kilometers and should take roughly {duration_min:.0f} minutes."
        )

    def _deliver_route_instructions(self, route: dict, chunk_size: int = 5) -> None:
        steps = route.get("steps", [])
        if not steps:
            self.speak("I couldn't retrieve detailed steps, but I'll guide you while we're on the move.")
            return

        for start in range(0, len(steps), chunk_size):
            end = min(start + chunk_size, len(steps))
            self.speak(f"Here are steps {start + 1} through {end}.")
            for idx in range(start, end):
                step = steps[idx]
                instruction = step.get("instruction") or "Continue straight"
                distance_m = step.get("distance_m", 0.0)
                if distance_m >= 1000:
                    distance_text = f"{distance_m / 1000:.2f} kilometers"
                else:
                    distance_text = f"{distance_m:.0f} meters"
                self.speak(f"Step {idx + 1}: {instruction} for about {distance_text}.")

            if end < len(steps):
                proceed = self.listen("Would you like me to continue with the next steps?", timeout=4, phrase_time_limit=2)
                if not proceed or not any(word in proceed for word in ["yes", "continue", "go ahead", "next"]):
                    self.speak("Alright, just let me know when you need the remaining directions.")
                    break

    def _start_navigation(self) -> None:
        if not self.destination:
            return
        try:
            route_start_text = self.start_location if self.start_location else None
            self.current_route = self.navigator.calculate_route(self.destination, start_text=route_start_text)
            self._deliver_route_summary(self.current_route)
            self._deliver_route_instructions(self.current_route)
            print("Voice destination:", self.destination)
        except Exception as err:
            print(f"Navigation error: {err}")
            self.speak("I couldn't fetch the walking directions right now, but I'll still assist you on the way.")

    def _speak_with_piper(self, text):
        """Generate speech using local Piper TTS."""
        if not self.piper_enabled:
            raise RuntimeError("Piper TTS is not configured")

        with tempfile.NamedTemporaryFile(delete=False, suffix='.wav') as fp:
            output_path = fp.name

        cmd = [
            self.piper_binary,
            "--model", self.piper_model_path,
            "--output_file", output_path,
            "--length_scale", str(self.piper_length_scale)
        ]

        if self.piper_speaker:
            cmd.extend(["--speaker", self.piper_speaker])

        try:
            completed = subprocess.run(
                cmd,
                input=text.encode('utf-8'),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True
            )

            self._play_audio(output_path)
        finally:
            try:
                os.unlink(output_path)
            except OSError:
                pass

    def _play_audio(self, filename):
        """Play audio using pygame"""
        try:
            pygame.mixer.music.load(filename)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                pygame.time.Clock().tick(10)
        except Exception as e:
            print(f"Audio playback error: {e}")

    def listen(self, prompt=None, timeout=5, phrase_time_limit=4):
        """Listen for speech and convert it to text"""
        if prompt:
            self.speak(prompt)
        
        with sr.Microphone() as source:
            print("\nListening... (speak now)")
            try:
                # Adjust for ambient noise
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                audio = self.recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit
                )
                text = self.recognizer.recognize_google(audio)
                print(f"You: {text}")
                return text.lower()
            except sr.WaitTimeoutError:
                self.speak("I didn't hear anything. Could you please repeat?")
                return None
            except sr.UnknownValueError:
                self.speak("I didn't catch that. Could you say that again?")
                return None
            except Exception as e:
                print(f"Error in listen(): {e}")
                self.speak("I'm having trouble with the microphone. Let's try again.")
                return None

    def get_destination(self):
        """Have a natural conversation to get destination"""
        self.speak("Where would you like to go today?")
        while True:
            response = self.listen()
            if response:
                self.destination = response
                self.speak(f"I heard: {response}. Is that correct?")
                confirm = self.listen(timeout=4, phrase_time_limit=3)
                if not confirm:
                    self.speak("I didn't catch that. Could you repeat the confirmation?")
                    continue

                if any(word in confirm for word in ["yes", "correct", "right", "that's right", "yeah", "sure"]):
                    self.speak(f"Great! I've set the destination to {self.destination}.")
                    return self.destination

                if any(word in confirm for word in ["no", "wrong", "incorrect", "nah", "nope"]):
                    correction = self._extract_correction_text(confirm)
                    if correction:
                        self.destination = correction
                        self.speak(f"Thanks! I've updated the destination to {correction}.")
                        return self.destination
                    self.speak("No problem. Please tell me the correct destination.")
                    continue

                self.speak("I'm not sure I understood. Please tell me again where you'd like to go.")

    def get_start_location(self):
        """Capture the user's starting point."""
        self.speak("Where are you starting from today?")
        while True:
            response = self.listen()
            if response:
                self.start_location = response
                self.speak(f"I heard: {response}. Is that correct?")
                confirm = self.listen(timeout=4, phrase_time_limit=3)
                if not confirm:
                    self.speak("I didn't catch that. Could you confirm again?")
                    continue

                if any(word in confirm for word in ["yes", "correct", "right", "that's right", "yeah", "sure"]):
                    self.speak(f"Great! I'll use {self.start_location} as your starting point.")
                    return self.start_location

                if any(word in confirm for word in ["no", "wrong", "incorrect", "nah", "nope"]):
                    correction = self._extract_correction_text(confirm)
                    if correction:
                        self.start_location = correction
                        self.speak(f"Thanks! Updated the starting point to {correction}.")
                        return self.start_location
                    self.speak("Got it. Please tell me where you're starting from.")
                    continue

                self.speak("I'm not sure I understood. Please say the starting location again.")

    def get_emergency_contact(self):
        """Have a natural conversation to get emergency contact"""
        self.speak("Now, could you please tell me your emergency contact number?")
        while True:
            response = self.listen()
            if response:
                # Extract digits from response
                digits = re.sub(r'\D', '', response)
                if len(digits) == 10:
                    self.emergency_contact = f"+91{digits}"
                    spelled = self._spell_digits(digits)
                    self.speak(f"I heard: {spelled}. Is this correct?")
                    confirm = self.listen(timeout=4, phrase_time_limit=3)
                    if not confirm:
                        self.speak("I didn't catch that. Could you confirm the number again?")
                        continue

                    if any(word in confirm for word in ["yes", "correct", "right", "yeah", "sure"]):
                        self.speak(f"Thank you! I've saved the emergency contact as {spelled}.")
                        return self.emergency_contact

                    if any(word in confirm for word in ["no", "wrong", "incorrect", "nah", "nope"]):
                        correction = self._extract_correction_text(confirm)
                        if correction:
                            corrected_digits = re.sub(r"\\D", "", correction)
                            if len(corrected_digits) == 10:
                                self.emergency_contact = f"+91{corrected_digits}"
                                spelled = self._spell_digits(corrected_digits)
                                self.speak(f"Great, I've updated the number to {spelled}.")
                                return self.emergency_contact
                        self.speak("No problem. Please say the correct number.")
                        continue

                    self.speak("I didn't catch that. Please confirm the number again.")
                else:
                    if digits:
                        self.speak(
                            "I need exactly 10 digits. I heard "
                            f"{self._spell_digits(digits)} which is {len(digits)} digits."
                        )
                    else:
                        self.speak("I didn't hear any digits. Could you please say the number again?")

    def run(self):
        self.speak("Hello! I'm your personal navigation assistant. Let's get started with your navigation.")

        # Get starting location
        self.get_start_location()

        # Get destination
        self.get_destination()

        # Get emergency contact
        self.speak("For your safety, I'll need an emergency contact number.")
        self.get_emergency_contact()

        self.speak("Great! I have everything I need. Let's start navigating.")
        self._start_navigation()

if __name__ == '__main__':
    try:
        print("Initializing voice assistant... (Press Ctrl+C to exit)")
        assistant = VoiceAssistant()
        assistant.run()  
    except KeyboardInterrupt:
        print("\nGoodbye!")
    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        pygame.quit()