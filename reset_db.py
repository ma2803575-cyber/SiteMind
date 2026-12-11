"""Wipe the demo database and rebuild it from the sample photos.

Usage:  python reset_db.py
"""
import os
import shutil

from sitemind import db
from sitemind.seed import seed

if __name__ == "__main__":
    for folder in (db.UPLOAD_DIR, db.THUMB_DIR):
        if os.path.isdir(folder):
            shutil.rmtree(folder)
    if os.path.exists(db.DB_PATH):
        os.remove(db.DB_PATH)
    print("cleared instance/")
    seed()
