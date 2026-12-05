"""Windows text-to-speech with built-in PowerShell and System.Speech."""
import base64
import os

SCRIPT = r"""
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$inputReader = New-Object System.IO.StreamReader ([Console]::OpenStandardInput()), ([Text.Encoding]::UTF8)
$text = $inputReader.ReadToEnd()
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice = $speaker.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $env:GAMECAST_SPEECH_LANG
    } | Select-Object -First 1
    if ($voice) {
        $speaker.SelectVoice($voice.VoiceInfo.Name)
    }
    if ($env:GAMECAST_SPEECH_WAV) {
        $speaker.SetOutputToWaveFile($env:GAMECAST_SPEECH_WAV)
    }
    $speaker.Speak($text)
} finally {
    $speaker.Dispose()
}
"""


def windows_speech(program, lang, wav=""):
    args = [program, "-NoLogo", "-NoProfile", "-NonInteractive",
            "-EncodedCommand", base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")]
    return args, dict(os.environ, GAMECAST_SPEECH_LANG=lang, GAMECAST_SPEECH_WAV=wav)
