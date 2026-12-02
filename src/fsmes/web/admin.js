/* Administration: people, roles, routings.

   The screen gates itself on users.manage rather than on a role name, for the
   same reason the API does - what matters is what you may do. */

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

let me = null;
let roles = [];
let capabilities = [];
let peopleWarned = false;   // the people-and-roles toast, once per page
let materials = [];
let userTotal = 0;
let userHasMore = false;
let userOffset = 0;
let userFilterRole = "";
let userFilterText = "";
let equipment = [];
let routings = [];
let routingText = "";
let routingMaterial = "";
let routingOffset = 0;

/* This plant's own page sizes, refresh clock and debounce - `[screens]`,
   read once in boot() through FS.settings(). Four literals here until
   2026-09-25, one of which (a 4000 ms toast) disagreed with common.js's
   3500 for no reason anybody could name. */
let ui = {};

async function api(path, options = {}) {
  const r = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  if (r.status === 401) { window.location = "/dashboard"; throw new Error("signed out"); }
  const data = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok) throw new Error((data && data.detail) || `${r.status} ${r.statusText}`);
  return data;
}

/* toast() was a copy of FS.toast with a different duration - 4000 here
   against common.js's 3500, two files disagreeing about how long a
   confirmation stays up. The copy is deleted rather than the disagreement
   settled: common.js is the one that every other screen already uses, and
   `[screens] toast_ms` is now the single number behind it. */
const toast = (message, kind = "good") => window.FS.toast(message, kind);

/* ---------- people ---------- */

function renderUsers(users) {
  const body = $("#users tbody");
  body.textContent = "";
  if (!users.length) { const tr = el("tr"); const td = el("td", "muted", "Nobody matches."); td.colSpan = 4; tr.append(td); body.append(tr); }
  for (const u of users) {
    const row = el("tr");
    row.appendChild(el("td", "mono", u.code));
    row.appendChild(el("td", null, u.name));

    const cell = el("td");
    const select = el("select");
    select.dataset.assist = "user-role-select";
    for (const role of roles) {
      const opt = el("option", null, role.name);
      opt.value = role.code;
      if (role.code === u.role) opt.selected = true;
      select.appendChild(opt);
    }
    select.addEventListener("change", async () => {
      try {
        await api(`/admin/users/${u.code}/role`, { method: "PUT", body: { role: select.value } });
        toast(`${u.code} is now ${select.value} — effective immediately`);
        await refresh();
      } catch (err) {
        toast(err.message, "bad");
        select.value = u.role;
      }
    });
    cell.appendChild(select);
    row.appendChild(cell);

    const signIn = el("td", u.can_sign_in ? "" : "muted", u.can_sign_in ? "yes" : "no");
    const reset = el("button", "ghost small", "Reset password…");
    reset.type = "button";
    reset.addEventListener("click", async () => {
      const password = window.prompt(`New password for ${u.code}:`);
      if (!password) return;
      try {
        await api(`/auth/users/${u.code}/password`, { method: "POST", body: { password } });
        toast(`${u.code}: password set`);
      } catch (err) { toast(err.message, "bad"); }
    });
    signIn.appendChild(document.createTextNode(" "));
    signIn.appendChild(reset);
    row.appendChild(signIn);
    body.appendChild(row);
  }
}

/* ---------- roles ---------- */

function renderRoles() {
  const list = $("#roles");
  list.textContent = "";
  for (const role of roles) {
    const card = el("div", "role");
    const head = el("div", "role-head");
    head.appendChild(el("strong", null, role.name));
    head.appendChild(el("span", "code", role.code));
    if (role.builtin) head.appendChild(el("span", "grant", "built-in"));
    card.appendChild(head);
    if (role.description) card.appendChild(el("p", null, role.description));

    const grants = el("div", "grants");
    if (!role.capabilities.length) {
      grants.appendChild(el("span", "grant", "nothing"));
    }
    for (const cap of role.capabilities) grants.appendChild(el("span", "grant", cap));
    card.appendChild(grants);

    const editRow = el("div", "role-actions");
    const edit = el("button", "ghost small", "Edit");
    edit.type = "button";
    edit.dataset.assist = "role-edit";
    edit.addEventListener("click", () => startRoleEdit(role));
    editRow.appendChild(edit);
    card.appendChild(editRow);
    if (!role.protected) {
      const actions = el("div", "role-actions");
      const del = el("button", "ghost", "Delete");
      del.addEventListener("click", async () => {
        try {
          await api(`/admin/roles/${role.code}`, { method: "DELETE" });
          toast(`${role.code} deleted`);
          await refresh();
        } catch (err) {
          // Refusals here are the system protecting itself - a role still held
          // by someone, or the admin role. Show the reason, it is specific.
          toast(err.message, "bad");
        }
      });
      actions.appendChild(del);
      card.appendChild(actions);
    }
    list.appendChild(card);
  }

  const select = $("#new-user-role");
  select.textContent = "";
  for (const role of roles) {
    const opt = el("option", null, role.name);
    opt.value = role.code;
    if (role.code === "operator") opt.selected = true;
    select.appendChild(opt);
  }
}

/* One form defines a role and redefines one. Which it is doing has to be
   visible, and there has to be a way back out - otherwise pressing Edit locks
   the screen into redefining that one role until somebody reloads the page. */

function startRoleEdit(role) {
  const f = $("#form-role");
  f.code.value = role.code;
  f.code.readOnly = true;
  f.name.value = role.name;
  f.description.value = role.description || "";
  document.querySelectorAll("#cap-checks input").forEach((b) => (b.checked = role.capabilities.includes(b.value)));
  f.dataset.editing = role.code;
  $("#role-form-title").textContent = `Edit ${role.code}`;
  $("#role-save").textContent = `Save ${role.code}`;
  $("#role-cancel").classList.remove("hidden");
  f.scrollIntoView({ behavior: "smooth", block: "center" });
}

function endRoleEdit() {
  const f = $("#form-role");
  f.reset();
  delete f.dataset.editing;
  f.code.readOnly = false;
  $("#role-form-title").textContent = "Define a role";
  $("#role-save").textContent = "Create role";
  $("#role-cancel").classList.add("hidden");
  document.querySelectorAll("#cap-checks input").forEach((b) => (b.checked = false));
}

function renderCapabilityChecks() {
  const grid = $("#cap-checks");
  grid.textContent = "";
  for (const cap of capabilities) {
    const label = el("label", "cap");
    const box = el("input");
    box.type = "checkbox";
    box.value = cap.name;
    label.appendChild(box);
    label.appendChild(el("code", null, cap.name));
    label.appendChild(el("span", "what", cap.description));
    grid.appendChild(label);
  }
}

/* ---------- routings ---------- */

function renderRoutings() {
  // One routing per material is the norm, so this is the plant's product
  // count: filtered and paged on the screen, with the total stated.
  const q = routingText.toLowerCase();
  const matching = routings.filter((r) =>
    (!routingMaterial || r.material === routingMaterial)
    && (!q || `${r.code} ${r.name}`.toLowerCase().includes(q)));
  const page = window.FS.clientPage(matching, routingOffset, ui.admin_routing_page_size);
  routingOffset = page.offset;
  const body = $("#routings tbody");
  body.textContent = "";
  if (!page.items.length) { const tr = el("tr"); const td = el("td", "muted", "No routing matches."); td.colSpan = 4; tr.append(td); body.append(tr); }
  for (const r of page.items) {
    const row = el("tr");
    row.appendChild(el("td", "mono", r.code));
    row.appendChild(el("td", null, r.name));
    row.appendChild(el("td", null, r.material));
    row.appendChild(el("td", "muted",
      r.operations.map((o) => `${o.seq} ${o.name} @ ${o.equipment} (cost center ${costCenterOf(o.equipment)})`)
        .join("  →  ")));
    body.appendChild(row);
  }
  $("#routing-count").textContent = window.FS.countText(page, routings.length);
  window.FS.pager($("#r-pager"), page, (offset) => { routingOffset = offset; renderRoutings(); });
}

/* The cost center a machine's work bills to, as the server reads it
   (`bills_to`, from `services/masterdata.cost_center`): a machine with none
   takes its cell's, a cell with none takes its line's. The engineer asked
   "which cost center does this step bill to" while defining a routing (walk,
   2026-11-12/13); the plant sets it once per line, so the machine's own
   column is blank on most plants. "unknown" only when nothing up the tree
   says. */
function costCenterOf(code) {
  const node = equipment.find((e) => e.code === code);
  return (node && node.bills_to) || "unknown";
}

function addOperationRow(seq) {
  const row = el("div", "op-row");
  const seqInput = el("input");
  seqInput.name = "seq"; seqInput.type = "number"; seqInput.value = seq; seqInput.step = 10;
  const nameInput = el("input");
  nameInput.name = "op-name"; nameInput.placeholder = "Operation";
  const machine = el("select");
  machine.name = "op-equipment";
  /* A new step starts on no machine. It used to start on the first node of
     the tree - the enterprise, "cost center unknown" - so a step whose
     picker was never touched was saved as run on the whole company, and
     every row read as if a machine had been chosen (card
     routing-to-cost-centers, 2026-12-02). */
  const none = el("option", null, "Choose a machine — it sets the cost center…");
  none.value = "";
  machine.appendChild(none);
  for (const e of equipment) {
    const opt = el("option", null, `${e.code} — ${e.name} · cost center ${costCenterOf(e.code)}`);
    opt.value = e.code;
    machine.appendChild(opt);
  }
  const remove = el("button", null, "×");
  remove.type = "button";
  remove.addEventListener("click", () => row.remove());

  /* Each box says which step it is: four rows of unnamed boxes read the
     same to a screen reader, and the engineer's walk could not tell step
     20's from step 10's (card routing-to-cost-centers, 2026-11-26). The
     names follow the step number when it is changed. */
  const name = () => {
    const step = seqInput.value || "?";
    seqInput.setAttribute("aria-label", `Step ${step} number`);
    nameInput.setAttribute("aria-label", `Step ${step} operation`);
    machine.setAttribute("aria-label", `Step ${step} machine`);
    remove.setAttribute("aria-label", `Remove step ${step}`);
  };
  seqInput.addEventListener("input", name);
  name();

  row.append(seqInput, nameInput, machine, remove);
  $("#ops").appendChild(row);
}

/* ---------- wiring ---------- */

$("#form-user").addEventListener("submit", async (event) => {
  event.preventDefault();
  const f = event.target;
  try {
    await api("/auth/users", { method: "POST", body: {
      code: f.code.value.trim().toUpperCase(),
      name: f.name.value.trim(),
      password: f.password.value,
      role: f.role.value,
    }});
    toast(`${f.code.value.toUpperCase()} created`);
    f.reset();
    await refresh();
  } catch (err) { toast(err.message, "bad"); }
});

$("#form-role").addEventListener("submit", async (event) => {
  event.preventDefault();
  const f = event.target;
  const chosen = [...document.querySelectorAll("#cap-checks input:checked")].map((b) => b.value);
  if (!chosen.length) { toast("A role that grants nothing is not a role.", "bad"); return; }
  try {
    const editing = f.dataset.editing;
    const was = roles.find((r) => r.code === editing);
    const body = {
      code: f.code.value.trim(),
      name: f.name.value.trim(),
      description: f.description.value.trim() || null,
      capabilities: chosen,
    };
    // The same form defines a role and redefines one; the difference is
    // whether Edit filled it. A redefinition is effective on everyone's next
    // action, because capabilities are read live.
    const saved = await api(editing ? `/admin/roles/${editing}` : "/admin/roles",
                            { method: editing ? "PUT" : "POST", body });
    if (!editing) {
      toast(`${f.code.value} created`);
    } else if (was && was.builtin && !saved.builtin) {
      // Worth saying out loud: it has left the set the product maintains, so
      // a later version adding a capability to this role will pass it by.
      toast(`${editing} redefined — effective immediately. It is this plant's own role now, `
            + "and no longer picks up capabilities added by later versions.");
    } else {
      toast(`${editing} redefined — effective immediately`);
    }
    endRoleEdit();
    await refresh();
  } catch (err) { toast(err.message, "bad"); }
});

$("#role-cancel").addEventListener("click", endRoleEdit);

$("#add-op").addEventListener("click", () => {
  addOperationRow(($("#ops").children.length + 1) * 10);
});

$("#form-routing").addEventListener("submit", async (event) => {
  event.preventDefault();
  const f = event.target;
  const operations = [...$("#ops").children].map((row) => ({
    seq: Number(row.querySelector('[name="seq"]').value),
    name: row.querySelector('[name="op-name"]').value.trim(),
    equipment: row.querySelector('[name="op-equipment"]').value,
  })).filter((o) => o.name);
  if (!operations.length) { toast("A routing needs at least one operation.", "bad"); return; }
  const unplaced = operations.filter((o) => !o.equipment).map((o) => o.seq);
  if (unplaced.length) {
    toast(`Choose a machine for step ${unplaced.join(", ")}: its cost center comes from it.`, "bad");
    return;
  }
  try {
    await api("/masterdata/routings", { method: "POST", body: {
      code: f.code.value.trim(),
      name: f.name.value.trim(),
      material: f.material.value,
      operations,
    }});
    toast(`${f.code.value} created with ${operations.length} operation(s)`);
    f.reset();
    $("#ops").textContent = "";
    addOperationRow(10);
    await refresh();
  } catch (err) { toast(err.message, "bad"); }
});

async function refresh() {
  try {
    const query = new URLSearchParams({ limit: String(ui.admin_user_page_size),
                                        offset: String(userOffset) });
    if (userFilterRole) query.set("role", userFilterRole);
    if (userFilterText) query.set("q", userFilterText);
    /* Settled one by one: routings are master data and the routing form
       needs nothing from people or roles. Under Promise.all one refused
       `/admin/...` call blanked the routing list too (the engineer's walk,
       every night from 2026-11-22). */
    const [rolesOut, usersOut, routingsOut] = await Promise.allSettled([
      api("/admin/roles"), api(`/admin/users?${query}`), api("/masterdata/routings"),
    ]);
    const settled = [rolesOut, usersOut, routingsOut];
    if (settled.some((r) => r.reason && r.reason.message === "signed out")) return;
    if (routingsOut.status === "fulfilled") {
      routings = routingsOut.value;
      renderRoutings();
    }
    FS.live(routingsOut.status === "fulfilled" || rolesOut.status === "fulfilled");
    if (rolesOut.status === "rejected" || usersOut.status === "rejected") {
      if (!peopleWarned) {
        peopleWarned = true;
        toast("Could not load people and roles — the routings still work; reload the page, or ask an admin to check your access.", "bad");
      }
      return;
    }
    roles = rolesOut.value;
    const users = usersOut.value;
    userTotal = users.total;
    userHasMore = users.has_more;
    renderRoles();
    renderUsers(users.items);
    $("#user-count").textContent = users.total === undefined ? ""
      : `— ${users.items.length} of ${users.total.toLocaleString()}${userFilterText || userFilterRole ? " matching" : ""}`;
    window.FS.pager($("#u-pager"), users, (offset) => { userOffset = offset; refresh(); });
    const roleSelect = $("#u-role");
    const keep = roleSelect.value;
    roleSelect.replaceChildren(new Option("Any role", ""), ...roles.map((r) => new Option(r.name, r.code)));
    if ([...roleSelect.options].some((o) => o.value === keep)) roleSelect.value = keep;
  } catch (err) {
    FS.live(false);
  }
}

/* Every read boot() makes is inside the one try: with the plant down, the
   first call that fails is `/auth/me`, and before this an uncaught rejection
   there left the header on "connecting…" with empty pickers and no word of
   why (the engineer's walk, 2026-11-13). Signed out is not a failure - api()
   has already sent the browser to the sign-in page. */
(async function boot() {
  try {
    me = await api("/auth/me");
    // Before any list is paged or any clock started.
    ui = await window.FS.settings();
    const allowed = (me.capabilities || []).includes("users.manage");
    $("#denied-who").textContent = `${me.name} (${me.role})`;
    $("#denied").classList.toggle("hidden", allowed);
    $("#admin-main").classList.toggle("hidden", !allowed);
    if (!allowed) { FS.live(true); return; }

    /* The capability list is only for defining a role; the routing form
       needs materials and machines alone, so a refused capability list
       leaves the role checkboxes empty and nothing else. */
    const [caps, mats, equip] = await Promise.allSettled([
      api("/admin/capabilities"), api("/masterdata/materials"), api("/masterdata/equipment"),
    ]);
    if (mats.status === "rejected") throw mats.reason;
    if (equip.status === "rejected") throw equip.reason;
    capabilities = caps.status === "fulfilled" ? caps.value.capabilities : [];
    materials = mats.value;
    equipment = equip.value;
  } catch (err) {
    if (err && err.message === "signed out") return;
    FS.live(false);
    toast("Could not load materials and machines — reload the page, or ask an admin to check the plant is running.", "bad");
    return;
  }

  renderCapabilityChecks();
  const select = $("#routing-material");
  for (const m of materials) {
    const opt = el("option", null, `${m.code} — ${m.name}`);
    opt.value = m.code;
    select.appendChild(opt);
    $("#r-material").appendChild(new Option(m.code, m.code));
  }
  let typing = null;
  $("#u-q").addEventListener("input", (e) => {
    clearTimeout(typing);
    typing = setTimeout(() => { userFilterText = e.target.value.trim(); userOffset = 0; refresh(); },
      ui.input_debounce_ms);
  });
  $("#u-role").addEventListener("change", (e) => { userFilterRole = e.target.value; userOffset = 0; refresh(); });
  $("#r-q").addEventListener("input", (e) => { routingText = e.target.value.trim(); routingOffset = 0; renderRoutings(); });
  $("#r-material").addEventListener("change", (e) => { routingMaterial = e.target.value; routingOffset = 0; renderRoutings(); });
  addOperationRow(10);

  await refresh();
  setInterval(refresh, ui.admin_refresh_ms);
})();
