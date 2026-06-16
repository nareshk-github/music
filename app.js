async function pollProgress(progressId) {
  const status = document.getElementById("status");
  const bar = document.getElementById("bar");

  while (true) {
    const res = await fetch(`/api/progress/${progressId}`);
    const data = await res.json();

    bar.style.width = `${data.progress || 0}%`;
    status.textContent = data.status || "working...";

    if (data.done) break;
    await new Promise(r => setTimeout(r, 500));
  }
}

function formatDuration(ms) {
  const total = Math.floor(ms / 1000);
  const min = Math.floor(total / 60);
  const sec = total % 60;
  return `${min}:${String(sec).padStart(2, "0")}`;
}

async function loadPlaylist() {
  const result = document.getElementById("result");

  const res = await fetch("/api/load_playlist", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({ playlist_url: window.PLAYLIST_URL })
  });

  const data = await res.json();

  if (!data.ok) {
    result.classList.remove("hidden");
    result.innerHTML = `<div class="card alert">Error: ${data.error}</div>`;
    return;
  }

  const playlist = data.playlist;
  await pollProgress(playlist.progress_id);

  let tracksHtml = playlist.tracks.map((t, i) => `
    <tr>
      <td>${i + 1}</td>
      <td>
        <div class="track">
          ${t.album_image ? `<img src="${t.album_image}" alt="">` : ""}
          <div>
            <strong>${t.name}</strong><br>
            <span>${t.artists}</span>
          </div>
        </div>
      </td>
      <td>${t.album}</td>
      <td>${formatDuration(t.duration_ms)}</td>
      <td>${t.preview_url ? `<a href="${t.preview_url}" target="_blank">Preview</a>` : "-"}</td>
    </tr>
  `).join("");

  result.classList.remove("hidden");
  result.innerHTML = `
    <div class="card">
      <div class="playlist-head">
        ${playlist.image ? `<img class="cover" src="${playlist.image}" alt="">` : ""}
        <div>
          <h2>${playlist.name}</h2>
          <p>${playlist.owner || ""}</p>
          <p>${playlist.description || ""}</p>
        </div>
      </div>

      <form id="zipForm" class="download-form">
        <button type="submit">Download ZIP</button>
      </form>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th><th>Track</th><th>Album</th><th>Duration</th><th>Preview</th>
            </tr>
          </thead>
          <tbody>${tracksHtml}</tbody>
        </table>
      </div>
    </div>
  `;

  document.getElementById("zipForm").addEventListener("submit", async (e) => {
    e.preventDefault();

    const zipRes = await fetch("/download_zip", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ playlist })
    });

    const blob = await zipRes.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${playlist.name}.zip`;
    a.click();
    window.URL.revokeObjectURL(url);
  });
}

loadPlaylist();
