#!/usr/bin/env python3
"""Web-Frontend für kita2ics: Dateien hochladen, Termine prüfen, .ics herunterladen."""

import os
import tempfile
from datetime import date
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request

import kita2ics

ALLOWED = {".pdf", ".txt", *kita2ics.SUPPORTED_IMAGE_TYPES}
EVENT_FIELDS = ["title", "date", "end_date", "all_day", "start_time", "end_time", "location", "description"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("MAX_UPLOAD_MB", "30")) * 1024 * 1024


@app.get("/")
def index():
    return render_template("index.html", exts=",".join(sorted(ALLOWED)))


@app.post("/convert")
def convert():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return jsonify(error="ANTHROPIC_API_KEY ist auf dem Server nicht gesetzt."), 500

    uploads = [f for f in request.files.getlist("files") if f.filename]
    if not uploads:
        return jsonify(error="Bitte mindestens eine Datei auswählen."), 400

    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for i, f in enumerate(uploads):
            ext = Path(f.filename).suffix.lower()
            if ext not in ALLOWED:
                return jsonify(error=f"Dateityp '{ext}' wird nicht unterstützt ({f.filename})."), 400
            p = Path(tmp) / f"upload{i}{ext}"
            f.save(p)
            paths.append(p)
        try:
            events = kita2ics.extract_events(paths, os.environ.get("MODEL", kita2ics.DEFAULT_MODEL))
        except Exception as exc:
            app.logger.exception("Extraktion fehlgeschlagen")
            return jsonify(error=f"Umwandlung fehlgeschlagen: {exc}"), 500

    if not events:
        return jsonify(error="Es wurden keine Termine gefunden."), 422
    stem = Path(uploads[0].filename).stem or "kalender"
    return jsonify(events=events, filename=f"{stem}.ics")


@app.post("/ics")
def ics():
    data = request.get_json(silent=True) or {}
    events = []
    for e in data.get("events", []):
        ev = {k: e[k] for k in EVENT_FIELDS if e.get(k) not in (None, "")}
        ev["all_day"] = bool(e.get("all_day", True))
        try:
            date.fromisoformat(ev["date"])
            if ev.get("end_date"):
                date.fromisoformat(ev["end_date"])
            if not ev["all_day"]:
                kita2ics.parse_hhmm(ev["start_time"])
                if ev.get("end_time"):
                    kita2ics.parse_hhmm(ev["end_time"])
            ev["title"]
        except (KeyError, ValueError):
            return jsonify(error=f"Ungültige Angaben bei Termin „{e.get('title', '?')}“."), 400
        events.append(ev)
    if not events:
        return jsonify(error="Keine Termine ausgewählt."), 400
    return Response(kita2ics.build_calendar(events).to_ical(), mimetype="text/calendar")


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="Upload zu groß."), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
