const API = location.port === "5500" ? "http://localhost:5000/api" : "/api";
const $ = (id) => document.getElementById(id);
const LABELS = { paid: "Paid", pending: "Awaiting payment", failed: "Not paid" };
let token = sessionStorage.getItem("bt_admin");
let timer = null;

function show(signedIn) {
  $("login").hidden = signedIn;
  $("bookings").hidden = !signedIn;
  $("signout").hidden = !signedIn;
}

function signOut() {
  clearInterval(timer);
  sessionStorage.removeItem("bt_admin");
  token = null;
  $("rows").replaceChildren();
  show(false);
}

// Customer text is always set as text, never as HTML
function cell(main, sub, className = "") {
  const td = document.createElement("td");
  td.className = className;
  td.append(main || "—");
  if (sub) {
    const small = document.createElement("small");
    small.textContent = sub;
    td.append(small);
  }
  return td;
}

function paymentCell(b) {
  const label = document.createElement("span");
  label.className = b.payment || "";
  label.textContent = LABELS[b.payment] || "No payment needed";
  const td = cell(label, b.mpesa_receipt);
  if (b.payment === "pending") {
    const check = document.createElement("button");
    check.className = "small";
    check.textContent = "Check";
    check.addEventListener("click", async () => {
      check.disabled = true;
      await fetch(`${API}/bookings/status/${b.order_id}`).catch(() => {});
      load();
    });
    label.after(check);
  }
  return td;
}

function render(bookings) {
  const paid = bookings.filter((b) => b.payment === "paid");
  $("total-bookings").textContent = bookings.length;
  $("total-paid").textContent =
    "KES " + paid.reduce((sum, b) => sum + b.amount_kes, 0).toLocaleString();
  $("paid-wrap").hidden = !bookings.some((b) => b.payment);
  $("empty").hidden = bookings.length > 0;
  $("rows").replaceChildren(
    ...bookings.map((b) => {
      const tr = document.createElement("tr");
      const booked = new Date(b.created_at);
      tr.append(
        cell(b.name),
        cell(b.phone, b.email),
        cell(b.preferred_date || "Date to be agreed", b.time_slot),
        cell(b.notes, "", "notes"),
        paymentCell(b),
        cell(booked.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }))
      );
      return tr;
    })
  );
}

async function load() {
  try {
    const res = await fetch(`${API}/admin/bookings`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (res.status === 401) return signOut();
    if (!res.ok) throw new Error();
    render((await res.json()).bookings);
    $("load-error").hidden = true;
  } catch {
    $("load-error").textContent = "Can't reach the server. Retrying…";
    $("load-error").hidden = false;
  }
}

function start() {
  show(true);
  load();
  clearInterval(timer);
  timer = setInterval(load, 5000);
}

$("login").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  try {
    const res = await fetch(`${API}/admin/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: $("password").value }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error);
    token = data.token;
    sessionStorage.setItem("bt_admin", token);
    $("password").value = "";
    start();
  } catch (err) {
    $("login-error").textContent = err.message || "Can't reach the server";
  }
});
$("signout").addEventListener("click", signOut);

if (token) start();
else show(false);
