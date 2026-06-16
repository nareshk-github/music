import base64
import io
import json
import os
import time
import zipfile
from threading import Lock

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file, session, redirect, url_for

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-key")

SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET")

progress_state = {}
progress_lock = Lock()


def get_spotify_token():
    if not SPOTIFY_CLIENT_ID or not SPOTIFY_CLIENT_SECRET:
        raise RuntimeError("Missing Spotify credentials")

    auth_str = f"{SPOTIFY_CLIENT_ID}:{SPOTIFY_CLIENT_SECRET}"
    b64_auth = base64.b64encode(auth_str.encode()).decode()

    resp = requests.post(
        "https://accounts.spotify.com/api/token",
        headers={"Authorization": f"Basic {b64_auth}"},
        data={"grant_type": "client_credentials"},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def extract_playlist_id(url_or_id):
    if "spotify.com/playlist/" in url_or_id:
        part = url_or_id.split("spotify.com/playlist/")[1]
        playlist_id = part.split("?")[0].split("/")[0]
        return playlist_id
    return url_or_id.strip()


def spotify_get(url, token, params=None):
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_playlist_data(playlist_id):
    token = get_spotify_token()

    playlist = spotify_get(
        f"https://api.spotify.com/v1/playlists/{playlist_id}",
        token,
        params={"fields": "name,description,images,owner(display_name),tracks.total"},
    )

    tracks = []
    limit = 100
    offset = 0
    total = playlist["tracks"]["total"]

    while offset < total:
        data = spotify_get(
            f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks",
            token,
            params={
                "limit": limit,
                "offset": offset,
                "fields": "items(track(name,artists(name),album(name,images,url),external_urls(spotify),duration_ms,preview_url)),next,total",
            },
        )

        for item in data.get("items", []):
            track = item.get("track")
            if not track:
                continue
            artists = ", ".join(a["name"] for a in track.get("artists", []))
            album = track.get("album", {})
            image = album.get("images", [{}])[0].get("url", "")
            tracks.append(
                {
                    "name": track.get("name", ""),
                    "artists": artists,
                    "album": album.get("name", ""),
                    "duration_ms": track.get("duration_ms", 0),
                    "spotify_url": track.get("external_urls", {}).get("spotify", ""),
                    "preview_url": track.get("preview_url", ""),
                    "album_image": image,
                }
            )

        offset += limit
        time.sleep(0.05)

    return {
        "name": playlist.get("name", "Playlist"),
        "description": playlist.get("description", ""),
        "owner": playlist.get("owner", {}).get("display_name", ""),
        "image": playlist.get("images", [{}])[0].get("url", ""),
        "tracks": tracks,
    }


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        playlist_url = request.form.get("playlist_url", "").strip()
        if not playlist_url:
            return render_template("index.html", error="Please paste a Spotify playlist URL.")

        session["playlist_url"] = playlist_url
        return redirect(url_for("playlist_view"))

    return render_template("index.html")


@app.route("/playlist")
def playlist_view():
    playlist_url = session.get("playlist_url")
    if not playlist_url:
        return redirect(url_for("index"))
    return render_template("playlist.html", playlist_url=playlist_url)


@app.route("/api/load_playlist", methods=["POST"])
def load_playlist():
    data = request.get_json(force=True)
    playlist_url = data.get("playlist_url", "")
    playlist_id = extract_playlist_id(playlist_url)

    progress_id = str(time.time()).replace(".", "")

    with progress_lock:
        progress_state[progress_id] = {"progress": 0, "status": "starting", "done": False}

    try:
        with progress_lock:
            progress_state[progress_id]["status"] = "fetching playlist"

        token = get_spotify_token()
        playlist_meta = spotify_get(
            f"https://api.spotify.com/v1/playlists/{playlist_id}",
            token,
            params={"fields": "name,description,images,owner(display_name),tracks.total"},
        )
        total = playlist_meta["tracks"]["total"]

        tracks = []
        limit = 100
        offset = 0

        while offset < total:
            with progress_lock:
                progress_state[progress_id]["status"] = f"loading tracks {min(offset, total)}/{total}"

            data = spotify_get(
                f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks",
                token,
                params={
                    "limit": limit,
                    "offset": offset,
                    "fields": "items(track(name,artists(name),album(name,images,url),external_urls(spotify),duration_ms,preview_url)),next,total",
                },
            )

            for item in data.get("items", []):
                track = item.get("track")
                if not track:
                    continue
                artists = ", ".join(a["name"] for a in track.get("artists", []))
                album = track.get("album", {})
                image = album.get("images", [{}])[0].get("url", "")
                tracks.append(
                    {
                        "name": track.get("name", ""),
                        "artists": artists,
                        "album": album.get("name", ""),
                        "duration_ms": track.get("duration_ms", 0),
                        "spotify_url": track.get("external_urls", {}).get("spotify", ""),
                        "preview_url": track.get("preview_url", ""),
                        "album_image": image,
                    }
                )

            offset += limit
            pct = int((min(offset, total) / max(total, 1)) * 100)
            with progress_lock:
                progress_state[progress_id]["progress"] = pct

        playlist = {
            "name": playlist_meta.get("name", "Playlist"),
            "description": playlist_meta.get("description", ""),
            "owner": playlist_meta.get("owner", {}).get("display_name", ""),
            "image": playlist_meta.get("images", [{}])[0].get("url", ""),
            "tracks": tracks,
            "progress_id": progress_id,
        }

        with progress_lock:
            progress_state[progress_id]["progress"] = 100
            progress_state[progress_id]["status"] = "complete"
            progress_state[progress_id]["done"] = True

        return jsonify({"ok": True, "playlist": playlist})

    except Exception as e:
        with progress_lock:
            progress_state[progress_id]["status"] = f"error: {str(e)}"
            progress_state[progress_id]["done"] = True
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/progress/<progress_id>")
def get_progress(progress_id):
    with progress_lock:
        state = progress_state.get(progress_id, {"progress": 0, "status": "unknown", "done": False})
    return jsonify(state)


@app.route("/download_zip", methods=["POST"])
def download_zip():
    data = request.get_json(force=True)
    playlist = data.get("playlist", {})
    tracks = playlist.get("tracks", [])

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("playlist.json", json.dumps(playlist, indent=2, ensure_ascii=False))

        csv_lines = ["name,artists,album,duration_ms,spotify_url,preview_url"]
        for t in tracks:
            row = [
                t.get("name", "").replace('"', '""'),
                t.get("artists", "").replace('"', '""'),
                t.get("album", "").replace('"', '""'),
                str(t.get("duration_ms", 0)),
                t.get("spotify_url", ""),
                t.get("preview_url", ""),
            ]
            csv_lines.append(",".join(f'"{x}"' for x in row))

        zf.writestr("tracks.csv", "\n".join(csv_lines))

    buffer.seek(0)
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"{playlist.get('name', 'playlist')}.zip",
        mimetype="application/zip",
    )


if __name__ == "__main__":
    app.run(debug=True)
