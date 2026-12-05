"""Nonblocking local audio monitor for an interactive session."""
import os
import shutil
import subprocess
import tempfile

from .voice import windows_speech


class Speaker:
    def __init__(self):
        self.process = None
        self.next_line = ""
        self.env = None
        powershell = shutil.which("powershell.exe") if os.name == "nt" else None
        if powershell:
            self.command, self.env = windows_speech(powershell, "zh")
            return
        for name, options in (("say", ["-v", "Tingting", "-f", "-"]), ("espeak-ng", ["-v", "cmn", "--stdin"]),
                              ("espeak", ["-v", "zh", "--stdin"])):
            program = shutil.which(name)
            if program:
                self.command = [program] + options
                return
        raise ValueError("--speak 需要系统语音（say、espeak-ng 或 Windows PowerShell）")

    def speak(self, text):
        if text:
            self.next_line = text
        if not self.next_line or self.process and self.process.poll() is None:
            return
        text, self.next_line = self.next_line, ""
        with tempfile.TemporaryFile() as script:
            script.write(text.encode("utf-8"))
            script.seek(0)
            self.process = subprocess.Popen(self.command, stdin=script,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.env)

    @property
    def speaking(self):
        return bool(self.next_line or self.process and self.process.poll() is None)

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
