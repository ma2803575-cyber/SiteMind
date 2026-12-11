"""
Download the Whisper model once, so the voice-note screen works offline.

Usage:  python scripts/setup_voice.py            # small model (~480 MB)
        SITEMIND_WHISPER=base python scripts/setup_voice.py   # smaller, rougher
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from faster_whisper import WhisperModel

size = os.environ.get("SITEMIND_WHISPER", "small")
print(f"downloading faster-whisper '{size}' (int8)...")
t = time.time()
WhisperModel(size, device="cpu", compute_type="int8")
print(f"ready in {time.time() - t:.1f}s. Voice notes now work offline.")
