// The page of the cross-camera system. Videos, cameras, alerts and settings come from /shared/system.js.
let shown = null;                    // the number of the person who is open
const clock = (at) => at.slice(11);

function walkCard(walk, text, button) {
  const card = make("article", { className: "walk" });
  if (walk.picture) card.append(make("img", { src: `/files/${walk.picture}`, alt: `Person ${walk.person ?? ""} at ${walk.camera}`, loading: "lazy" }));
  card.append(make("div", {}, make("b", { textContent: walk.camera }), make("br"), clock(walk.at), make("br"), text, ...(button ? [make("br"), button] : [])));
  return card;
}

const action = (title, work) => {
  const button = make("button", { type: "button", className: "quiet", textContent: title });
  button.addEventListener("click", () => attempt(work));
  return button;
};

async function showPeople() {
  await loadStart();
  const chosen = $("people-camera").value;
  $("people-camera").replaceChildren(make("option", { value: "", textContent: "any camera" }), ...system.cameras.map((camera) => make("option", { value: camera.name, textContent: camera.name })));
  $("people-camera").value = system.cameras.some((camera) => camera.name === chosen) ? chosen : "";
  const people = await getJson(`/api/people?${new URLSearchParams({ camera: $("people-camera").value, only_moved: $("only-moved").checked })}`);
  $("people").replaceChildren(...people.map((person) => {
    const button = make("button", { type: "button", className: "item person" });
    if (person.picture) button.append(make("img", { src: `/files/${person.picture}`, alt: "", loading: "lazy" }));
    button.append(make("b", { textContent: `Person ${person.person}` }), make("span", { className: "soft", textContent: `${person.first} · ${person.walks.map((walk) => walk.camera).join(" → ")}` }));
    button.setAttribute("aria-current", person.person === shown);
    button.addEventListener("click", () => attempt(() => openPerson(person.person)));
    return button;
  }));
  if (!people.length) $("people").append(make("p", { className: "soft", textContent: "Nobody yet. Add videos of at least two cameras, or try the sample." }));
}

async function openPerson(number) {
  const person = await getJson(`/api/people/${number}`);
  shown = number;
  $("person").hidden = false;
  $("person-title").textContent = `Person ${number}`;
  $("person-text").textContent = `Seen by ${person.cameras} ${person.cameras === 1 ? "camera" : "cameras"}, from ${person.first}, for ${person.minutes} minutes.`;
  $("way").replaceChildren(...person.walks.map((walk) => walkCard(walk, `${Math.round(walk.seconds)} s`, person.walks.length > 1 && action("Not this person", async () => {
    await callApi(`/api/walks/${walk.id}/split`, { method: "POST" });
    await openPerson(number);
    await showPeople();
  }))));
  drawPlan(await getJson(`/api/people/${number}/path`));
  $("similar").replaceChildren();
  const first = person.walks.find((walk) => walk.picture);
  if (first) {
    const walks = (await getJson(`/api/walks/${first.id}/similar`)).filter((walk) => walk.person !== number).slice(0, 4);
    $("similar").append(...walks.map((walk) => walkCard(walk, `Person ${walk.person}, ${percent(walk.similar)}`, action("Same person", () => join(number, walk.person)))));
  }
  document.querySelectorAll(".person.item").forEach((button) => button.setAttribute("aria-current", button.querySelector("b").textContent === `Person ${number}`));
}

async function join(number, other) {
  const person = await sendJson("POST", `/api/people/${number}/join`, { with: other });
  await openPerson(person.person);
  await showPeople();
}

// The way on the floor plan: one line per camera, with a dot at the start.
function drawPlan(walks) {
  const box = $("plan"), points = walks.flatMap((walk) => walk.points);
  box.replaceChildren();
  if (points.length < 2) return;
  const xs = points.map(([x]) => x), ys = points.map(([, y]) => y);
  const left = Math.min(...xs) - 1, top = Math.max(...ys) + 1, width = Math.max(...xs) + 1 - left, height = top - Math.min(...ys) + 1;
  const plan = shape("svg", { class: "plan", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Way on the floor plan" }, box);
  walks.forEach((walk, number) => {
    const colour = `var(--series-${number % 2 + 1})`, line = walk.points.map(([x, y]) => `${x - left},${top - y}`);
    const drawn = shape("polyline", { points: line.join(" "), fill: "none", stroke: colour, "stroke-width": 2.5, "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round" }, plan);
    shape("title", {}, drawn, walk.camera);
    const [x, y] = line[0].split(",");
    shape("circle", { cx: x, cy: y, r: Math.max(width, height) / 90, fill: colour }, plan);
  });
  box.append(make("p", { className: "soft", textContent: `The way on the floor plan. The plan is ${width.toFixed(0)} × ${height.toFixed(0)} metres here, and a dot is where a camera saw the person first.` }));
}

async function showReport(query) {
  $("csv").href = `/api/history.csv?${query}`;
  const reply = await getJson(`/api/history?${query}`);
  $("totals").replaceChildren(makeStats([[reply.people, "people"], [reply.more_cameras, "seen by more than one camera"], [reply.minutes, "minutes here (middle value)"]]));
  drawChart($("chart"), reply.rows, [{ key: "people", name: "New people" }]);
  $("moves").replaceChildren(reply.moves.length ? makeTable(["From", "To", "People", "Usual time"], reply.moves.map((move) => [move.from, move.to, move.people, `${Math.round(move.seconds)} s`])) : make("p", { className: "soft", textContent: "Nobody was seen by two cameras." }));
  $("per-camera").replaceChildren(makeTable(["Camera", "People"], reply.cameras.map((camera) => [camera.camera, camera.people])));
}

$("people-camera").addEventListener("change", () => attempt(showPeople));
$("only-moved").addEventListener("change", () => attempt(showPeople));
$("join").addEventListener("click", () => attempt(() => join(shown, Number($("other").value))));
$("forget").addEventListener("click", () => attempt(async () => {
  if (!confirm(`Delete all pictures and data of person ${shown}?`)) return;
  await callApi(`/api/people/${shown}`, { method: "DELETE" });
  $("person").hidden = true;
  await showPeople();
}));
setupDrop("search-drop", (file) => attempt(async () => {
  const form = new FormData();
  form.append("file", file);
  const walks = await (await callApi("/api/search", { method: "POST", body: form })).json();
  $("found").replaceChildren(...walks.map((walk) => walkCard(walk, `${walk.person ? `Person ${walk.person}, ` : ""}${percent(walk.similar)}`, walk.person && action("Open", async () => { openTab("history"); await openPerson(walk.person); }))));
  if (!walks.length) $("found").append(make("p", { className: "soft", textContent: "There are no people to compare with yet." }));
}, "Searching…"));

startSystem({
  shapes: [{ name: "floor", label: "Floor rectangle", points: 4, ground: true, hint: "Optional. Click the four corners of a rectangle on the floor: near left, near right, far right, far left. With its real size and place, the system knows where people are, and strangers are mixed up less often." }],
  fields: [
    { name: "width", label: "Real width (m)", value: 0 }, { name: "length", label: "Real length (m)", value: 0 },
    { name: "x", label: "Near left corner on the plan: x (m)", value: 0 }, { name: "y", label: "Near left corner on the plan: y (m)", value: 0 }, { name: "turn", label: "Direction on the plan (degrees)", value: 0 },
  ],
  showResult: (video, box) => {
    const result = video.result;
    box.append(makeStats([[result.people, "people"], [result.seen_elsewhere, "also seen by another camera"], [result.not_used, "too short or too small to compare"]]));
    const open = make("button", { type: "button", className: "quiet", textContent: "Show the people" });
    open.addEventListener("click", () => openTab("history"));
    box.append(make("div", { className: "row" }, open));
  },
  history: ["People", showPeople],
  more: [["report", "Report", setupFilters($("filters"), showReport)], ["search", "Search", () => {}]],
});
