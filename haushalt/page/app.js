// Draws what the program sends. No date, colour or label is computed here.

const $ = (selector) => document.querySelector(selector);
const form = $("#form");
const field = (name) => form.elements.namedItem(name);

const UNITS = { days: "Tage", weeks: "Wochen", months: "Monate", years: "Jahre" };
const SILENT = "Das Programm antwortet nicht.";

let wall = null;
let open = null; // the entry in the panel: {id, item, shownDue}
let opened = 0; // counts openings, so that a late answer does not replace a newer panel

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function request(method, path, body) {
  const options = { method };
  if (method !== "GET") {
    options.headers = { "Content-Type": "application/json", "X-Haushalt": "1" };
    options.body = JSON.stringify(body ?? {});
  }
  try {
    const response = await fetch(path, options);
    return { ok: response.ok, body: await response.json() };
  } catch {
    return { ok: false, body: { error: SILENT, field: "" } };
  }
}

function showProblems(problems) {
  $("#problems").replaceChildren(...problems.map((p) => element("p", p.code, p.text)));
}

async function refresh() {
  const answer = await request("GET", "/api/wall");
  if (answer.ok) render(answer.body);
  else showProblems([{ code: "silent", text: answer.body.error }]);
}

function entryButton(item, className) {
  const button = element("button", `${className} ${item.kind} ${item.tone}`);
  button.type = "button";
  button.title = [item.title, item.label, item.date_text, item.countdown, item.note]
    .filter(Boolean)
    .join("\n");
  button.addEventListener("click", () => openEntry(item));
  return button;
}

function tile(item) {
  const button = entryButton(item, "tile");
  const name = item.label ? `${item.label}: ${item.title}` : item.title;
  button.append(element("strong", "", item.countdown), element("span", "", name));
  return button;
}

function row(month) {
  const node = element("div", "row");
  const days = element("div", "days");
  days.dataset.today = month.today ?? "";
  for (const item of month.items) {
    const button = entryButton(item, "entry");
    button.dataset.day = item.day;
    const text = item.older ? `${item.title} (seit ${item.date_text})` : item.title;
    const name = item.label ? `${item.label}: ${text}` : text;
    button.append(
      element("span", "day", item.older ? "‹" : item.day),
      element("span", "name", name),
    );
    days.append(button);
  }
  const count = element("div", month.count >= 3 ? "count many" : "count", month.count || "");
  node.append(element("div", "month", month.label), days, count);
  return node;
}

// Places each entry on its day; entries that would overlap go into further lines.
function place() {
  for (const days of document.querySelectorAll(".days")) {
    const width = days.clientWidth;
    if (!width) continue;
    const column = width / 31;
    days.style.setProperty("--column", `${column}px`);
    const lines = [];
    const buttons = [...days.querySelectorAll(".entry")];
    for (const button of buttons) {
      button.classList.remove("flipped");
      button.style.left = "0";
    }
    // All widths are read before any entry moves, so the browser lays out only once.
    const sizes = buttons.map((button) => button.offsetWidth);
    for (const [index, button] of buttons.entries()) {
      const day = Number(button.dataset.day);
      const size = sizes[index];
      let left = (day - 1) * column;
      if (left + size > width) {
        button.classList.add("flipped");
        left = Math.max(0, day * column - size);
      }
      let line = lines.findIndex((taken) =>
        taken.every(([from, to]) => left + size <= from || left >= to),
      );
      if (line < 0) line = lines.push([]) - 1;
      lines[line].push([left, left + size + 4]);
      button.style.left = `${left}px`;
      button.style.top = `${line * 28}px`;
    }
    days.style.height = `${Math.max(1, lines.length) * 28}px`;
    days.querySelector(".today")?.remove();
    if (days.dataset.today) {
      const today = element("div", "today");
      today.style.left = `${(Number(days.dataset.today) - 1) * column}px`;
      days.prepend(today); // behind the entries, so that no name is crossed out
    }
  }
}

function render(next) {
  wall = next;
  showProblems(wall.problems);
  $("#empty").hidden = !wall.empty;
  $("#content").hidden = wall.empty;
  $("#new").hidden = wall.empty;

  $("#tiles").replaceChildren(...wall.next.map(tile));

  const header = element("div", "row");
  const numbers = element("div", "numbers");
  for (let day = 1; day <= 31; day++) numbers.append(element("span", "", day));
  header.append(element("div"), numbers, element("div"));
  $("#planner").replaceChildren(header, ...wall.months.map(row));

  $("#beyond").hidden = wall.beyond.length === 0;
  $("#beyond ul").replaceChildren(
    ...wall.beyond.map((item) => {
      const button = entryButton(item, "beyond");
      button.textContent = `${item.date_text} · ${item.title} · ${item.countdown}`;
      const line = element("li");
      line.append(button);
      return line;
    }),
  );
  place();
}

function showErrors(error) {
  for (const node of form.querySelectorAll(".error")) node.textContent = "";
  if (!error) return;
  const target = form.querySelector(`.error[data-for="${CSS.escape(error.field ?? "")}"]`);
  // A field of the other kind is not shown; its message goes to the foot of the form.
  const shown = target && !target.closest("[hidden]");
  (shown ? target : form.querySelector('.error[data-for=""]')).textContent = error.error;
}

function showKind() {
  const contract = field("kind").value === "cancellation";
  form.querySelector(".contract").hidden = !contract;
  form.querySelector(".repeat").hidden = contract;
  form.querySelector(".renewal").hidden = !field("renews").checked;
  field("lead_days").placeholder = { maintenance: 7, inspection: 28, cancellation: 42 }[
    field("kind").value
  ];
}

function number(name) {
  const value = field(name).value.trim();
  if (value === "") return null;
  return /^\d+$/.test(value) ? Number(value) : value;
}

function draft() {
  const kind = field("kind").value;
  const common = {
    kind,
    title: field("title").value,
    note: field("note").value,
    lead_days: number("lead_days"),
  };
  const period = (name) => ({ n: number(`${name}_n`), unit: field(`${name}_unit`).value });
  if (kind === "cancellation") {
    return {
      ...common,
      contract_end: field("contract_end").value,
      notice: period("notice"),
      renewal: field("renews").checked ? period("renewal") : null,
    };
  }
  return {
    ...common,
    first_due: field("first_due").value,
    every: period("every"),
    mode: field("mode").value,
  };
}

let previews = 0;
async function preview() {
  const number = ++previews;
  const target = $("#preview");
  if (field("kind").value !== "cancellation" || !field("contract_end").value) {
    target.textContent = "";
    return;
  }
  // The name plays no part in the date, so it must not be missing for the preview.
  const answer = await request("POST", "/api/preview", {
    ...draft(),
    title: "Vorschau",
    note: "",
    entry: open?.id ?? null,
  });
  if (number === previews) target.textContent = answer.ok ? answer.body.text : answer.body.error;
}

function fill(entry) {
  form.reset();
  field("every_n").value = 1;
  field("every_unit").value = "years";
  field("notice_n").value = 3;
  field("notice_unit").value = "months";
  field("renewal_n").value = 12;
  field("renewal_unit").value = "months";
  if (entry) {
    for (const name of ["kind", "title", "note", "lead_days"]) field(name).value = entry[name];
    const periods = { every: entry.every, notice: entry.notice, renewal: entry.renewal };
    for (const [name, period] of Object.entries(periods)) {
      if (!period) continue;
      field(`${name}_n`).value = period.n;
      field(`${name}_unit`).value = period.unit;
    }
    if (entry.kind === "cancellation") {
      field("contract_end").value = entry.contract_end;
      field("renews").checked = entry.renewal !== null;
    } else {
      field("first_due").value = entry.first_due;
      field("mode").value = entry.mode;
    }
  }
  // A job stays a job and a contract stays a contract.
  for (const option of field("kind").options) {
    option.disabled =
      !!entry && (option.value === "cancellation") !== (entry.kind === "cancellation");
  }
}

const CONFIRM = {
  delete: ["Löschen", "Wirklich löschen?"],
  cancel: ["Gekündigt", "Wirklich gekündigt?"],
};

function showPanel(item, entry) {
  open = { id: entry?.id, item, shownDue: entry?.first_due };
  fill(entry);
  showKind();
  showErrors(null);
  $("#panel").className = item ? `${item.kind} ${item.tone}` : "";
  $("#panel-title").textContent = item ? item.title : "Neuer Eintrag";
  $("#panel-info").textContent = item
    ? [item.kind_label, item.label, item.countdown, item.date_text].filter(Boolean).join(" · ")
    : "";
  for (const action of ["tick", "cancel", "delete"]) {
    $(`#${action}`).hidden = !item?.can.includes(action);
  }
  for (const [action, [label]] of Object.entries(CONFIRM)) {
    $(`#${action}`).textContent = label;
    delete $(`#${action}`).dataset.armed;
  }
  $("#panel").hidden = false;
  field("title").focus();
  preview();
}

async function openEntry(item) {
  const number = ++opened;
  const answer = await request("GET", `/api/entries/${item.ref.entry}`);
  if (number !== opened) return;
  if (answer.ok) showPanel(item, answer.body);
  else {
    await refresh();
    showProblems([...wall.problems, { code: "gone", text: answer.body.error }]);
  }
}

function openNew() {
  opened++;
  showPanel(null, null);
}

function closePanel() {
  opened++;
  open = null;
  $("#panel").hidden = true;
}

async function send(method, path, body) {
  const buttons = [...form.querySelectorAll("button:not(#close)")];
  const number = opened;
  for (const button of buttons) button.disabled = true;
  const answer = await request(method, path, body);
  for (const button of buttons) button.disabled = false;
  if (answer.ok) {
    render(answer.body);
    if (number === opened) closePanel();
    // The run that follows may have something to report.
    setTimeout(refresh, 1500);
  } else if (number === opened) showErrors(answer.body);
}

function confirmed(action) {
  const button = $(`#${action}`);
  if (button.dataset.armed) return true;
  button.dataset.armed = "yes";
  button.textContent = CONFIRM[action][1];
  return false;
}

for (const select of form.querySelectorAll('select[name$="_unit"]')) {
  for (const [value, label] of Object.entries(UNITS)) select.add(new Option(label, value));
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if ($("#save").disabled) return;
  if (open.id) {
    send("PUT", `/api/entries/${open.id}`, { ...draft(), shown_due: open.shownDue ?? null });
  } else send("POST", "/api/entries", draft());
});
form.addEventListener("input", () => {
  showKind();
  preview();
});
$("#tick").addEventListener("click", () => send("POST", "/api/tick", open.item.ref));
$("#cancel").addEventListener("click", () => {
  if (confirmed("cancel")) send("POST", `/api/entries/${open.id}/cancel`);
});
$("#delete").addEventListener("click", () => {
  if (confirmed("delete")) send("DELETE", `/api/entries/${open.id}`);
});
$("#close").addEventListener("click", closePanel);
$("#first").addEventListener("click", openNew);
$("#new").addEventListener("click", openNew);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closePanel();
});
window.addEventListener("resize", place);
window.addEventListener("focus", refresh);
setInterval(refresh, 60_000);
document.fonts.ready.then(place);
refresh();
