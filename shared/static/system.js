// The page parts that all systems share. A system calls startSystem() with its own drawings, fields and result view.
const system = { cameras: [], samples: [], shown: null, timer: null, options: {} };

function make(tag, properties = {}, ...children) {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...children);
  return element;
}

function makeTable(titles, rows) {
  const head = make("tr", {}, ...titles.map((title) => make("th", { textContent: title })));
  const body = rows.map((row) => make("tr", {}, ...row.map((cell) => (cell instanceof Node ? make("td", {}, cell) : make("td", { textContent: cell ?? "–" })))));
  return make("div", { className: "scroll" }, make("table", {}, make("thead", {}, head), make("tbody", {}, ...body)));
}

const makeStats = (numbers) => make("div", { className: "stats" }, ...numbers.map(([value, name]) => make("div", {}, make("b", { textContent: value ?? "–" }), make("span", { textContent: name }))));
const getJson = async (url) => (await callApi(url)).json();
const sendJson = async (method, url, body) => (await callApi(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();

// Run something from a click. A failure is shown in the status line and never lost.
async function attempt(action, busy = "") {
  try {
    if (busy) setStatus(busy, "busy");
    await action();
    if (busy) setStatus("");
  } catch (error) { setStatus(error.message, "error"); }
}

// ---------- Tabs ----------

function setupTabs(names, onOpen) {
  const nav = $("tabs");
  names.forEach(([id, title]) => {
    const button = make("button", { type: "button", textContent: title, id: `tab-${id}` });
    button.setAttribute("role", "tab");
    button.addEventListener("click", () => openTab(id));
    nav.append(button);
  });
  nav.setAttribute("role", "tablist");
  window.openTab = (id) => {
    names.forEach(([other]) => {
      $(other).hidden = other !== id;
      $(`tab-${other}`).setAttribute("aria-selected", other === id);
    });
    setStatus("");
    attempt(async () => onOpen[id]?.());
  };
  openTab(names[0][0]);
}

// ---------- Videos ----------

const VIDEOS = `
<div class="grid"><div class="stack">
  <div class="card"><h2>Add a video</h2>
    <div class="row" id="samples"></div>
    <div class="row"><label class="field">Camera <input type="text" id="camera" list="camera-names" value="Camera 1" maxlength="40"></label><datalist id="camera-names"></datalist>
    <label class="field">Recorded at <input type="datetime-local" id="recorded"></label></div>
    <p></p>
    <label class="drop" id="drop"><input type="file" accept="video/*"><b>Choose a video</b> or drop it here<br><span class="soft">MP4, WebM, MOV or AVI, up to 200 MB</span></label>
  </div>
  <div class="card"><h2>Videos</h2><div class="list" id="videos-list"></div></div>
</div>
<div class="card" id="video" hidden><h2 id="video-title"></h2><p class="soft" id="video-state"></p><progress id="video-progress" max="1" hidden></progress>
  <div id="video-result" class="stack"></div>
  <div class="row"><button class="quiet" id="again" type="button">Process again</button><button class="quiet" id="stop" type="button">Stop</button><button class="quiet" id="delete" type="button">Delete</button></div>
</div></div>`;

const isBusy = (video) => ["waiting", "running"].includes(video.status);

async function refreshVideos() {
  clearTimeout(system.timer);
  const videos = await getJson("/api/videos");
  const list = $("videos-list");
  list.replaceChildren(...videos.map((video) => {
    const button = make("button", { type: "button", className: "item" }, make("b", { textContent: video.camera }), make("span", { className: video.status === "failed" ? "tag bad" : "tag", textContent: video.status }),
      make("span", { className: "soft", textContent: `${video.recorded_at} · ${video.name}` }));
    if (video.status === "running") button.append(make("progress", { max: 1, value: video.progress }));
    button.setAttribute("aria-current", video.id === system.shown);
    button.addEventListener("click", () => attempt(() => showVideo(video.id)));
    return button;
  }));
  if (!videos.length) list.append(make("p", { className: "soft", textContent: "No videos yet. Try the sample." }));
  const shown = videos.find((video) => video.id === system.shown);
  if (shown && (isBusy(shown) || $("video").dataset.busy === "yes")) await showVideo(shown.id, false);
  if (videos.some(isBusy)) system.timer = setTimeout(() => attempt(refreshVideos), 1000);
}

async function showVideo(id, refresh = true) {
  const video = await getJson(`/api/videos/${id}`);
  system.shown = id;
  $("video").hidden = false;
  $("video").dataset.busy = isBusy(video) ? "yes" : "no";
  $("video-title").textContent = `${video.camera}, ${video.recorded_at}`;
  $("video-state").textContent = { waiting: "Waiting for the videos before it.", running: `Working: ${Math.round(video.progress * 100)}%`, done: `Done in ${video.result.seconds_needed} seconds.` }[video.status] ?? video.message;
  $("video-progress").hidden = video.status !== "running";
  $("video-progress").value = video.progress;
  $("again").hidden = $("delete").hidden = isBusy(video);
  $("stop").hidden = !isBusy(video);
  const box = $("video-result");
  if (video.status !== "done") box.replaceChildren();
  else {
    const parts = [];
    if (video.result.video) parts.push(make("video", { src: `/files/${video.result.video}`, controls: true, muted: true, preload: "metadata" }));
    const own = make("div", { className: "stack" });
    box.replaceChildren(...parts, own);
    await system.options.showResult(video, own);
  }
  if (refresh) await refreshVideos();
}

async function addVideos(request, busy) {
  await attempt(async () => {
    const reply = await (await request()).json();
    await loadStart();
    await showVideo(reply.videos ? reply.videos[0] : reply.id);
  }, busy);
}

function setupVideos() {
  $("videos").innerHTML = VIDEOS;                 // our own fixed text, nothing from a visitor
  setupDrop("drop", (file) => {
    const form = new FormData();
    form.append("file", file);
    form.append("camera", $("camera").value);
    form.append("recorded_at", $("recorded").value);
    addVideos(() => callApi("/api/videos", { method: "POST", body: form }), "Saving the video…");
  });
  $("again").addEventListener("click", () => attempt(async () => { await callApi(`/api/videos/${system.shown}/again`, { method: "POST" }); await showVideo(system.shown); }));
  $("stop").addEventListener("click", () => attempt(async () => { await callApi(`/api/videos/${system.shown}/stop`, { method: "POST" }); await refreshVideos(); }));
  $("delete").addEventListener("click", () => attempt(async () => {
    if (!confirm("Delete this video and everything that was found in it?")) return;
    await callApi(`/api/videos/${system.shown}`, { method: "DELETE" });
    system.shown = null;
    $("video").hidden = true;
    await refreshVideos();
  }));
}

async function loadStart() {
  Object.assign(system, await getJson("/api/start"));
  $("camera-names").replaceChildren(...system.cameras.map((camera) => make("option", { value: camera.name })));
  $("samples").replaceChildren(...system.samples.map((sample) => {
    const button = make("button", { type: "button", textContent: sample.title });
    button.addEventListener("click", () => addVideos(() => callApi(`/api/samples/${encodeURIComponent(sample.name)}`, { method: "POST" }), "Loading the sample…"));
    return button;
  }));
}

// ---------- Cameras: draw lines and areas on the picture ----------

const CAMERAS = `
<div class="card wide"><h2>Camera set-up</h2>
  <p class="soft" id="no-camera">Add a video first. Its first picture is then shown here.</p>
  <div id="camera-form" hidden>
    <div class="row"><label class="field">Camera <select id="camera-choice"></select></label></div>
    <div class="row" id="shapes"></div><p class="status" id="hint"></p>
    <canvas class="board" id="board"></canvas>
    <p></p><div class="fields" id="camera-fields"></div>
    <div class="row"><button type="button" id="save-camera">Save</button><span class="soft">Then press "Process again" at the video.</span></div>
  </div>
</div>`;
const board = { setup: {}, shape: null, image: new Image() };

function drawBoard() {
  const canvas = $("board"), pen = canvas.getContext("2d");
  if (!board.image.naturalWidth) return;
  canvas.width = board.image.naturalWidth;
  canvas.height = board.image.naturalHeight;
  pen.drawImage(board.image, 0, 0);
  pen.lineWidth = Math.max(2, canvas.width / 320);
  pen.font = `600 ${Math.max(14, canvas.width / 45)}px system-ui`;
  system.options.shapes.forEach((shape, number) => {
    const points = (board.setup[shape.name] ?? []).map(([x, y]) => [x * canvas.width / 100, y * canvas.height / 100]);
    pen.strokeStyle = pen.fillStyle = ["#ffc800", "#4cc3ff", "#ff7ac6"][number % 3];
    pen.beginPath();
    points.forEach(([x, y], i) => (i ? pen.lineTo(x, y) : pen.moveTo(x, y)));
    if (points.length > 2) { pen.closePath(); pen.globalAlpha = 0.18; pen.fill(); pen.globalAlpha = 1; }
    pen.stroke();
    points.forEach(([x, y], i) => {
      pen.beginPath(); pen.arc(x, y, pen.lineWidth * 2, 0, 7); pen.fill();
      if (points.length > 2) pen.fillText(i + 1, x + pen.lineWidth * 3, y - pen.lineWidth * 2);
    });
    if (points.length === 2) {
      // Side A is on the left when you go from the first point to the second one.
      const [[x1, y1], [x2, y2]] = points, length = Math.hypot(x2 - x1, y2 - y1) || 1, far = canvas.width / 22;
      const middle = [(x1 + x2) / 2, (y1 + y2) / 2], left = [(y2 - y1) / length * far, -(x2 - x1) / length * far];
      pen.textAlign = "center"; pen.textBaseline = "middle";
      pen.fillText("A", middle[0] + left[0], middle[1] + left[1]);
      pen.fillText("B", middle[0] - left[0], middle[1] - left[1]);
      pen.textAlign = "start"; pen.textBaseline = "alphabetic";
    }
  });
}

function chooseShape(shape) {
  board.shape = shape;
  document.querySelectorAll("#shapes button").forEach((button) => button.classList.toggle("quiet", button.dataset.shape !== shape.name));
  $("hint").textContent = shape.hint;
}

function openCamera(name) {
  const camera = system.cameras.find((one) => one.name === name);
  board.setup = structuredClone(camera.setup);
  board.image.onload = drawBoard;
  board.image.src = `/files/${camera.picture}`;
  chooseShape(system.options.shapes[0]);
  $("camera-fields").replaceChildren(...(system.options.fields ?? []).map((field) => {
    const input = field.choices ? make("select", {}, ...field.choices.map((choice) => make("option", { value: choice, textContent: choice }))) : make("input", { type: "number", step: "any", min: 0 });
    input.value = board.setup[field.name] ?? field.value;
    input.dataset.field = field.name;
    return make("label", { className: "field" }, field.label, input);
  }));
}

function setupCameras() {
  $("cameras").innerHTML = CAMERAS;
  $("shapes").append(...system.options.shapes.map((shape) => {
    const button = make("button", { type: "button", textContent: shape.label });
    button.dataset.shape = shape.name;
    button.addEventListener("click", () => {
      board.setup[shape.name] = [];
      if (shape.ground) delete board.setup.metres;      // the old places belong to the old points
      chooseShape(shape);
      drawBoard();
    });
    return button;
  }));
  $("board").addEventListener("click", (event) => {
    const area = $("board").getBoundingClientRect(), shape = board.shape;
    const point = [100 * (event.clientX - area.left) / area.width, 100 * (event.clientY - area.top) / area.height].map((value) => Math.round(Math.min(100, Math.max(0, value)) * 100) / 100);
    const points = board.setup[shape.name] ?? [];
    board.setup[shape.name] = shape.points && points.length >= shape.points ? [point] : [...points, point];
    if (shape.ground) delete board.setup.metres;
    drawBoard();
  });
  $("camera-choice").addEventListener("change", () => openCamera($("camera-choice").value));
  $("save-camera").addEventListener("click", () => attempt(async () => {
    document.querySelectorAll("#camera-fields [data-field]").forEach((input) => { board.setup[input.dataset.field] = input.type === "number" ? Number(input.value) : input.value; });
    const name = $("camera-choice").value;
    await sendJson("PUT", `/api/cameras/${encodeURIComponent(name)}`, board.setup);
    await loadStart();
    openCamera(name);
    setStatus("Saved.");
  }));
}

async function showCameras() {
  await loadStart();
  const ready = system.cameras.filter((camera) => camera.picture);
  $("no-camera").hidden = ready.length > 0;
  $("camera-form").hidden = !ready.length;
  if (!ready.length) return;
  const before = $("camera-choice").value;
  $("camera-choice").replaceChildren(...ready.map((camera) => make("option", { value: camera.name, textContent: camera.name })));
  if (ready.some((camera) => camera.name === before)) $("camera-choice").value = before;
  openCamera($("camera-choice").value);
}

// ---------- Alerts ----------

const ALERTS = `
<div class="card wide"><h2>Alerts</h2>
  <div class="row"><label class="field">Show <select id="event-state"><option value="">all</option><option value="new">new</option><option value="confirmed">confirmed</option><option value="false alarm">false alarms</option></select></label>
  <label class="field">Kind <select id="event-kind"><option value="">all</option></select></label>
  <a class="button quiet" href="/api/events.csv" download>Download as CSV</a></div>
  <p class="soft" id="event-count"></p><div class="events" id="events-list"></div>
</div>`;

function eventCard(event) {
  const state = make("span", { className: event.state === "false alarm" ? "tag bad" : "tag", textContent: event.state });
  const body = make("div", {}, make("b", { textContent: event.text }), make("div", { className: "soft", textContent: `${event.at} · ${event.camera}` }), state);
  const buttons = make("div", { className: "row" });
  for (const [title, value] of [["Right", "confirmed"], ["False alarm", "false alarm"]]) {
    const button = make("button", { type: "button", className: "quiet", textContent: title, disabled: event.state === value });
    button.addEventListener("click", () => attempt(async () => { await sendJson("PATCH", `/api/events/${event.id}`, { state: value }); await showAlerts(); }));
    buttons.append(button);
  }
  body.append(buttons);
  const card = make("article", { className: "event" });
  if (event.picture) card.append(make("img", { src: `/files/${event.picture}`, alt: event.text, loading: "lazy" }));
  card.append(body);
  return card;
}

async function showAlerts() {
  const query = new URLSearchParams({ state: $("event-state").value, kind: $("event-kind").value });
  const reply = await getJson(`/api/events?${query}`);
  const chosen = $("event-kind").value;
  $("event-kind").replaceChildren(make("option", { value: "", textContent: "all" }), ...reply.kinds.map((kind) => make("option", { value: kind, textContent: kind })));
  $("event-kind").value = chosen;
  const checked = reply.counts.filter((row) => row.state !== "new").reduce((sum, row) => sum + row.count, 0);
  const right = reply.counts.filter((row) => row.state === "confirmed").reduce((sum, row) => sum + row.count, 0);
  $("event-count").textContent = reply.events.length ? (checked ? `${right} of ${checked} checked alerts were right.` : "Tell the system which alerts were right. The share is then shown here.") : "No alerts.";
  $("events-list").replaceChildren(...reply.events.map(eventCard));
}

function setupAlerts() {
  $("alerts").innerHTML = ALERTS;
  $("event-state").addEventListener("change", () => attempt(showAlerts));
  $("event-kind").addEventListener("change", () => attempt(showAlerts));
}

// ---------- Settings ----------

async function showSettings() {
  const fields = await getJson("/api/settings");
  const inputs = {};
  const rows = fields.map((field) => {
    let input;
    if (field.kind === "yes/no") input = make("input", { type: "checkbox", checked: field.value });
    else if (field.choices.length) input = make("select", {}, ...field.choices.map((choice) => make("option", { value: choice, textContent: choice })));
    else if (field.kind === "number") input = make("input", { type: "number", step: "any", min: field.low ?? "", max: field.high ?? "" });
    else input = make("textarea", { rows: 3 });
    if (field.kind !== "yes/no") input.value = field.value;
    input.id = `setting-${field.name}`;
    inputs[field.name] = () => (field.kind === "yes/no" ? input.checked : field.kind === "number" ? (input.value === "" ? null : Number(input.value)) : input.value);
    const row = make("div", { className: "setting" }, make("label", { htmlFor: input.id, textContent: field.label }), input);
    if (field.help) row.append(make("small", { textContent: field.help }));
    return row;
  });
  const save = make("button", { type: "button", textContent: "Save" });
  save.addEventListener("click", () => attempt(async () => {
    await sendJson("PUT", "/api/settings", Object.fromEntries(Object.entries(inputs).map(([name, read]) => [name, read()])));
    setStatus("Saved. The new settings are used from now on.");
  }));
  $("settings").replaceChildren(make("div", { className: "card wide" }, make("h2", { textContent: "Settings" }), ...rows, make("div", { className: "row" }, save)));
}

// ---------- Start ----------

// options: shapes, fields, showResult(video, box), history: [title, function], more: [[id, title, function], ...]
async function startSystem(options) {
  system.options = options;
  setupVideos();
  setupCameras();
  setupAlerts();
  await attempt(loadStart);
  const more = options.more ?? [];
  const pages = [["videos", "Videos"], ["history", options.history[0]], ...more.map(([id, title]) => [id, title]), ["alerts", "Alerts"], ["cameras", "Cameras"], ["settings", "Settings"]];
  setupTabs(pages, { videos: refreshVideos, history: options.history[1], ...Object.fromEntries(more.map(([id, , open]) => [id, open])), alerts: showAlerts, cameras: showCameras, settings: showSettings });
}

// ---------- Filters for the history: camera, from, to, and per hour or per day ----------

// Draws the filters into `box` and calls `onChange` with the query text. The choice stays when the tab is opened again.
function setupFilters(box, onChange) {
  const camera = make("select", {}), start = make("input", { type: "datetime-local" }), end = make("input", { type: "datetime-local" });
  const group = make("select", {}, make("option", { value: "hour", textContent: "per hour" }), make("option", { value: "day", textContent: "per day" }));
  const field = (label, input) => make("label", { className: "field" }, label, input);
  box.className = "row";
  box.append(field("Camera", camera), field("From", start), field("To", end), field("Show", group));
  const read = () => new URLSearchParams({ camera: camera.value, start: start.value, end: end.value, group: group.value }).toString();
  box.querySelectorAll("select, input").forEach((input) => input.addEventListener("change", () => attempt(() => onChange(read()))));
  return async () => {
    await loadStart();
    const before = camera.value;
    camera.replaceChildren(make("option", { value: "", textContent: "all cameras" }), ...system.cameras.map((one) => make("option", { value: one.name, textContent: one.name })));
    camera.value = system.cameras.some((one) => one.name === before) ? before : "";
    await onChange(read());
  };
}

const percent = (share) => (share === null || share === undefined ? "–" : `${Math.round(share * 100)}%`);
const smallPicture = (name, text) => (name ? make("img", { className: "thumb", src: `/files/${name}`, alt: text, loading: "lazy" }) : "");
