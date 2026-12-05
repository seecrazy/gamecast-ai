"""Nonblocking local audio monitor for an interactive session."""
import shutil
import subprocess
import tempfile


class Speaker:
    def __init__(self):
        for name, options in (("say", ["-v", "Tingting", "-f", "-"]), ("espeak-ng", ["-v", "cmn", "--stdin"]),
                              ("espeak", ["-v", "zh", "--stdin"])):
            program = shutil.which(name)
            if program:
                self.command = [program] + options
                self.process = None
                self.next_line = ""
                return
        raise ValueError("--speak 需要安装 say、espeak-ng 或 espeak")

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
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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
