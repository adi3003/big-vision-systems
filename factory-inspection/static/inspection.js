// The page of the inspection station. The shared parts (tabs, tables, settings) come from /shared/system.js.
const page = { product: null, photo: null, picture: new Image(), box: null };
const api = (path = "") => `/api/products/${page.product.id}${path}`;

// ---------- Products ----------

async function loadProducts(choose) {
  const reply = await getJson("/api/start");
  $("product").replaceChildren(...reply.products.map((product) => make("option", { value: product.id, textContent: product.name })));
  $("samples").replaceChildren(...reply.samples.map((sample) => {
    const button = make("button", { type: "button", textContent: sample.title });
    button.addEventListener("click", () => addProduct(() => callApi(`/api/samples/${encodeURIComponent(sample.name)}`, { method: "POST" })));
    return button;
  }));
  $("product-table").replaceChildren(reply.products.length ? makeTable(["Product", "Version", ""], reply.products.map((product) => {
    const button = make("button", { type: "button", className: "quiet", textContent: "Delete" });
    button.addEventListener("click", () => attempt(async () => {
      if (!confirm(`Delete ${product.name} with all its photos and versions?`)) return;
      await callApi(`/api/products/${product.id}`, { method: "DELETE" });
      await loadProducts();
    }));
    return [product.name, product.version, button];
  })) : make("p", { className: "soft", textContent: "No products yet." }));
  const before = choose ?? page.product?.id;
  const chosen = reply.products.find((product) => product.id === before) ?? reply.products[0];
  $("no-product").hidden = Boolean(chosen);
  $("line").hidden = !chosen;
  if (chosen) { $("product").value = chosen.id; showProduct(await getJson(`/api/products/${chosen.id}`)); }
  else { page.product = null; $("version").hidden = true; }
}

function showProduct(product) {
  if (page.product?.id !== product.id) { page.photo = null; $("part").hidden = true; $("gain").replaceChildren(); }
  page.product = product;
  $("version").hidden = false;
  $("version").textContent = `version ${product.version}`;
  $("waiting").textContent = product.waiting ? `${product.waiting} ${product.waiting === 1 ? "correction is" : "corrections are"} waiting.` : "Nothing new to learn. Correct a part that was judged wrong.";
  $("learn").disabled = !product.waiting;
}

async function addProduct(request) {
  await attempt(async () => {
    const product = await (await request()).json();
    await loadProducts(product.id);
    openTab("inspect");
  }, "Looking at the photos… The first time, the model is downloaded (about 90 MB).");
}

const photoForm = (files, fields) => {
  const form = new FormData();
  Object.entries(fields).forEach(([name, value]) => form.append(name, value));
  [...files].forEach((file) => form.append("files", file));
  return form;
};

// ---------- One part ----------

async function showParts() {
  if (!page.product) return;
  const parts = await getJson(api(`/photos?${$("show").value}`));
  $("parts").replaceChildren(...parts.map((part) => {
    const button = make("button", { type: "button", className: "part" });
    if (part.file) button.append(make("img", { src: `/files/${part.file}`, alt: "", loading: "lazy" }));
    const wrong = part.label && part.label !== part.verdict;
    button.append(make("div", {}, make("span", { className: part.verdict === "defect" ? "tag bad" : "tag", textContent: part.verdict }), part.label ? (wrong ? ` corrected: ${part.label}` : " confirmed") : ""));
    button.setAttribute("aria-current", part.id === page.photo?.id);
    button.addEventListener("click", () => attempt(async () => showPart(await getJson(`/api/photos/${part.id}`))));
    return button;
  }));
  if (!parts.length) $("parts").append(make("p", { className: "soft", textContent: "No parts yet." }));
}

function showPart(photo) {
  page.photo = photo;
  page.box = photo.area;
  $("part").hidden = false;
  $("part-title").textContent = `Part ${photo.id}: ${photo.verdict}`;
  const said = photo.label ? ` A person said: ${photo.label}.` : "";
  const now = photo.version === page.product.version ? "" : ` Version ${page.product.version} says now: ${photo.now.verdict} (${percent(photo.now.score / photo.now.limit)} of the limit).`;
  $("part-text").textContent = `Score ${percent(photo.score / photo.score_limit)} of the limit, with version ${photo.version}.${said}${now}`;
  $("say-nothing").hidden = !photo.label;
  page.picture.onload = drawPart;
  page.picture.src = `/files/${photo.file}`;
  document.querySelectorAll(".part").forEach((button) => button.setAttribute("aria-current", "false"));
}

// Colour every patch that is close to the limit or above it. Above the limit the colour is strong.
function drawPart() {
  const canvas = $("photo"), pen = canvas.getContext("2d"), cells = page.photo.cells;
  canvas.width = page.picture.naturalWidth;
  canvas.height = page.picture.naturalHeight;
  pen.drawImage(page.picture, 0, 0);
  if ($("colours").checked) {
    const small = make("canvas", { width: cells[0].length, height: cells.length }), dots = small.getContext("2d");
    cells.forEach((row, y) => row.forEach((share, x) => {
      dots.fillStyle = `rgba(235, 60, 10, ${Math.min(0.75, Math.max(0, share - 0.6))})`;
      dots.fillRect(x, y, 1, 1);
    }));
    pen.drawImage(small, 0, 0, canvas.width, canvas.height);
  }
  if (page.box) {
    const [left, top, right, bottom] = page.box;
    pen.lineWidth = Math.max(2, canvas.width / 250);
    pen.strokeStyle = "#ffc800";
    pen.strokeRect(left * canvas.width / 100, top * canvas.height / 100, (right - left) * canvas.width / 100, (bottom - top) * canvas.height / 100);
  }
}

function setupDrawing() {
  const canvas = $("photo");
  let start = null;
  const place = (event) => {
    const area = canvas.getBoundingClientRect();
    return [(event.clientX - area.left) / area.width, (event.clientY - area.top) / area.height].map((value) => Math.round(1000 * Math.min(1, Math.max(0, value))) / 10);
  };
  canvas.addEventListener("pointerdown", (event) => { start = place(event); canvas.setPointerCapture(event.pointerId); });
  canvas.addEventListener("pointermove", (event) => {
    if (!start) return;
    const end = place(event);
    page.box = [Math.min(start[0], end[0]), Math.min(start[1], end[1]), Math.max(start[0], end[0]), Math.max(start[1], end[1])];
    drawPart();
  });
  canvas.addEventListener("pointerup", () => {
    start = null;
    if (page.box && (page.box[2] - page.box[0] < 0.5 || page.box[3] - page.box[1] < 0.5)) { page.box = null; drawPart(); }      // only a click
  });
}

const judge = (label) => attempt(async () => {
  const photo = await sendJson("PATCH", `/api/photos/${page.photo.id}`, { label, area: label === "defect" ? page.box : null });
  showProduct(await getJson(api()));
  showPart(photo);
  await showParts();
});

async function learn() {
  await attempt(async () => {
    const before = page.product.versions.find((version) => version.number === page.product.version);
    showProduct(await sendJson("POST", api("/learn"), {}));
    const after = page.product.versions.at(-1);
    const row = (name, read) => [name, read(before.result), read(after.result)];
    $("gain").replaceChildren(make("p"), after.result.good && after.result.defect ? makeTable(["On the check photos", `Version ${before.number}`, `Version ${after.number}`], [
      row("Defects missed", (result) => `${result.missed} of ${result.defect}`), row("False alarms", (result) => `${result.false_alarms} of ${result.good}`),
      row("Defect ranked above good", (result) => percent(result.ranking)),
    ]) : make("p", { className: "soft", textContent: "Add check photos in the tab Versions to see how much better it got." }));
    if (page.photo) showPart(await getJson(`/api/photos/${page.photo.id}`));
    await showParts();
  }, "Learning…");
}

// ---------- Versions and history ----------

async function showVersions() {
  if (!page.product) return;
  showProduct(await getJson(api()));
  const product = page.product, share = (part, all) => (all ? Math.round(1000 * part / all) / 10 : null);
  const measured = product.versions.filter((version) => version.result.good && version.result.defect);
  drawChart($("chart"), measured.map(({ number, result }) => ({ label: `v${number}`, missed: share(result.missed, result.defect), alarms: share(result.false_alarms, result.good) })),
    [{ key: "missed", name: "Defects missed" }, { key: "alarms", name: "False alarms" }], { kind: "line", unit: "%" });
  $("version-table").replaceChildren(makeTable(["Version", "Learned from", "Missed", "False alarms", "Ranking", ""], product.versions.map(({ number, at, photos, result }) => {
    const button = make("button", { type: "button", className: "quiet", textContent: number === product.version ? "in use" : "Use this", disabled: number === product.version });
    button.addEventListener("click", () => attempt(async () => { await callApi(api(`/versions/${number}/use`), { method: "POST" }); await showVersions(); }));
    return [`${number} (${at})`, `${photos} photos`, `${result.missed} of ${result.defect}`, `${result.false_alarms} of ${result.good}`, percent(result.ranking), button];
  })));
}

const filters = { start: make("input", { type: "datetime-local" }), end: make("input", { type: "datetime-local" }), group: make("select", {}, make("option", { value: "hour", textContent: "per hour" }), make("option", { value: "day", textContent: "per day" })) };

async function showHistory() {
  if (!page.product) return;
  const query = new URLSearchParams(Object.entries(filters).map(([name, input]) => [name, input.value]));
  $("csv").href = api(`/photos.csv?${query}`);
  const { total, rows } = await getJson(api(`/history?${query}`));
  $("totals").replaceChildren(makeStats([[total.parts, "parts"], [total.defects, "defects"], [total.share === null ? null : `${total.share}%`, "share of defects"], [total.judged ? `${total.wrong} of ${total.judged}` : null, "judged parts were wrong"]]));
  drawChart($("chart-parts"), rows, [{ key: "good", name: "Good" }, { key: "defects", name: "Defects" }]);
  const { alarms } = await getJson(api());
  $("alarms").replaceChildren(alarms.length ? makeTable(["Time", "Alarm"], alarms.map((alarm) => [alarm.at, alarm.text])) : make("p", { className: "soft", textContent: "No alarms." }));
}

// ---------- Start ----------

function setupPhotos(id, onFiles) {
  const input = $(id).querySelector("input");
  input.addEventListener("change", () => { if (input.files.length) onFiles([...input.files]); input.value = ""; });
}

setupDrop("drop", (file) => attempt(async () => {
  const form = new FormData();
  form.append("file", file);
  showPart(await (await callApi(api("/inspect"), { method: "POST", body: form })).json());
  await showParts();
}, "Checking the part…"));
setupPhotos("first-drop", (files) => addProduct(() => callApi("/api/products", { method: "POST", body: photoForm(files, { name: $("name").value }) })));
setupPhotos("check-drop", (files) => attempt(async () => {
  await callApi(api("/check"), { method: "POST", body: photoForm(files, { label: $("check-label").value }) });
  await showVersions();
}, "Measuring all versions…"));
setupDrawing();
$("say-good").addEventListener("click", () => judge("good"));
$("say-defect").addEventListener("click", () => judge("defect"));
$("say-nothing").addEventListener("click", () => judge(""));
$("learn").addEventListener("click", learn);
$("colours").addEventListener("change", drawPart);
$("show").addEventListener("change", () => attempt(showParts));
$("product").addEventListener("change", () => attempt(async () => { await loadProducts(Number($("product").value)); openTab("inspect"); }));
$("filters").append(...[["From", "start"], ["To", "end"], ["Show", "group"]].map(([label, name]) => make("label", { className: "field" }, label, filters[name])));
Object.values(filters).forEach((input) => input.addEventListener("change", () => attempt(showHistory)));

attempt(loadProducts).then(() => setupTabs(
  [["inspect", "Inspect"], ["versions", "Versions"], ["history", "History"], ["products", "Products"], ["settings", "Settings"]],
  { inspect: showParts, versions: showVersions, history: showHistory, products: () => loadProducts(), settings: showSettings },
));
