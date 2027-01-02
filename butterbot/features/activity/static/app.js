// Butterbot's Activity page (decisions 0019, 0020): sign in through Discord,
// then play today's blackjack run and see the boards. The server deals every
// card and checks every move; the page only draws what it's sent. Every value
// is set with textContent, never as HTML.
import { DiscordSDK } from "./discord-sdk.js";

const $ = (id) => document.getElementById(id);
const statusLine = $("status");
const inDiscord = new URLSearchParams(location.search).has("frame_id");
// Inside Discord the page's own requests go through its proxy's /.proxy path.
const api = (path) => `${inDiscord ? "/.proxy" : ""}/api/${path}`;
const number = (n) => Number(n).toLocaleString("en-US");
const money = (n) => `$${number(n)}`;
const short = (n) =>
  `$${Number(n).toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 })}`;
const signed = (n) => (n > 0 ? `+${number(n)}` : n < 0 ? `−${number(-n)}` : "±0");
const MOVE_NAMES = { h: "hit", s: "stand", d: "double", p: "split", f: "fold" };

// The next deal comes at midnight on the server's clock, shown in the
// player's own time.
function nextDeal() {
  const now = new Date();
  const midnight = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1);
  return new Date(midnight).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function say(text, error = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle("error", error);
}

class Busy extends Error {}
class Refused extends Error {}

let token = null;
let sdk = null;
let period = "today";
let state = null;
let waiting = false;
let refusal = null; // why the last move was refused, shown until the next one

async function json(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(api(path), { ...options, headers });
  if (response.status === 429) throw new Busy(path);
  if (response.status === 400) throw new Refused((await response.json()).error);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

// ---------------- You and who's here ----------------

function showMe(me) {
  $("me-name").textContent = me.name;
  $("wallet").textContent = money(me.wallet);
  $("bank").textContent = `${money(me.bank)} of ${short(me.bank_cap)}`;
  $("streak").textContent = `${me.streak} ${me.streak === 1 ? "day" : "days"}`;
  $("me").hidden = false;
}

function showPeople(participants, myId) {
  $("people").replaceChildren(
    ...participants.map((p) => {
      const item = document.createElement("li");
      item.textContent = p.nickname || p.global_name || p.username;
      if (p.id === myId) item.classList.add("you");
      return item;
    }),
  );
  $("here").hidden = false;
}

// ---------------- The run ----------------

function cardsOf(cards) {
  return cards.map((card) => {
    const face = document.createElement("span");
    const hidden = card === "?";
    face.className = hidden ? "card back" : "card";
    face.textContent = hidden ? "" : card;
    face.setAttribute("aria-label", hidden ? "hidden card" : card);
    return face;
  });
}

function seat(label, hand) {
  const row = document.createElement("div");
  row.className = hand.active ? "seat active" : "seat";
  const who = document.createElement("span");
  who.className = "who";
  who.textContent = label;
  const cards = document.createElement("span");
  cards.className = "cards";
  cards.replaceChildren(...cardsOf(hand.cards));
  const value = document.createElement("span");
  value.className = "value";
  value.textContent = hand.value;
  const note = document.createElement("span");
  note.className = "note";
  note.textContent = `bet ${number(hand.bet)}`;
  if (hand.result) {
    note.textContent += ` · ${hand.result} ${signed(hand.net)}`;
    note.classList.add(hand.net > 0 ? "win" : hand.net < 0 ? "lose" : "push");
  }
  row.append(who, cards, value, note);
  return row;
}

function outcomeText(run) {
  if (run.phase === "done") return `That's today's run. New cards at ${nextDeal()}.`;
  if (run.table && run.table.net !== null) {
    return `Last hand: ${signed(run.table.net)} chips. Place your next bet.`;
  }
  return run.phase === "bet" ? "Place your bet." : "";
}

function showRun(run) {
  const phase = run.phase;
  $("progress").textContent =
    phase === "done"
      ? `Finished with ${number(run.chips)} chips (${signed(run.chips - run.start)})`
      : `Hand ${run.hand} of ${run.hands} · ${number(run.chips)} chips`;
  const days = state ? state.streak : 0;
  if (days > 1) $("progress").textContent += ` · 🔥 ${days} days in a row`;
  const table = run.table;
  $("table").hidden = !table;
  if (table) {
    $("dealer").replaceChildren(...cardsOf(table.dealer));
    const dealerValue = table.dealer_value;
    $("dealer-value").textContent =
      dealerValue === null ? "" : dealerValue > 21 ? `${dealerValue} · bust` : dealerValue;
    const many = table.hands.length > 1;
    $("hands").replaceChildren(
      ...table.hands.map((hand, i) => seat(many ? `Hand ${i + 1}` : "You", hand)),
    );
  }
  const outcome = $("outcome");
  outcome.textContent = refusal || outcomeText(run);
  outcome.classList.toggle("error", Boolean(refusal));
  const bet = $("bet");
  bet.hidden = phase !== "bet";
  if (phase === "bet") {
    const amount = $("amount");
    amount.min = run.min_bet;
    amount.max = run.chips;
    if (!amount.value || Number(amount.value) > run.chips) {
      amount.value = Math.min(100, run.chips);
    }
  }
  $("moves").hidden = phase !== "play";
  for (const button of $("moves").querySelectorAll("button")) {
    button.disabled = waiting || !run.can[MOVE_NAMES[button.dataset.move]];
  }
  for (const button of bet.querySelectorAll("button")) button.disabled = waiting;
  $("game").hidden = false;
}

// ---------------- Boards ----------------

function boardRow(row) {
  const item = document.createElement("li");
  if (row.you) item.classList.add("you");
  const place = document.createElement("span");
  place.className = "place";
  place.textContent = ["🥇", "🥈", "🥉"][row.place - 1] || `${row.place}.`;
  const name = document.createElement("span");
  name.className = "who-name";
  name.textContent = row.name;
  const score = document.createElement("span");
  score.className = "score";
  score.textContent = number(row.score);
  if (period === "week") score.textContent += ` · ${row.days}d`;
  item.append(place, name, score);
  return item;
}

function showBoard() {
  const rows = state.boards[period];
  const where = state.server ? "This server" : "Everyone";
  const what = period === "week" ? "chips added up over this week's runs" : "today's chips";
  $("board-note").textContent = `${where} · ${what}`;
  for (const tab of document.querySelectorAll("[data-period]")) {
    tab.setAttribute("aria-selected", String(tab.dataset.period === period));
  }
  if (rows.length) {
    $("board").replaceChildren(...rows.map(boardRow));
  } else {
    const empty = document.createElement("li");
    empty.textContent =
      period === "today" ? "Nobody has finished today's run yet. Be first!" : "No runs this week yet.";
    $("board").replaceChildren(empty);
  }
  $("boards").hidden = false;
}

function show(next) {
  state = next;
  showRun(state.run);
  showBoard();
}

async function act(action) {
  if (waiting) return;
  waiting = true;
  refusal = null;
  showRun(state.run);
  try {
    const body = { action, guild: sdk.guildId, channel: sdk.channelId };
    state = await json("blackjack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (error) {
    if (!(error instanceof Refused)) throw error;
    refusal = error.message;
  } finally {
    waiting = false;
    show(state);
  }
}

function wireControls() {
  $("bet").addEventListener("submit", (event) => {
    event.preventDefault();
    const amount = Math.floor(Number($("amount").value));
    if (!Number.isFinite(amount) || amount <= 0) {
      refusal = `Type a bet in the box: ${number(state.run.min_bet)} to ${number(state.run.chips)} chips.`;
      showRun(state.run);
      return;
    }
    act(`b:${amount}`).catch(failed);
  });
  for (const button of document.querySelectorAll("[data-share]")) {
    button.addEventListener("click", () => {
      const run = state.run;
      const share = Number(button.dataset.share);
      $("amount").value =
        share === 0 ? run.min_bet : Math.max(run.min_bet, Math.floor(run.chips * share));
    });
  }
  for (const button of document.querySelectorAll("[data-move]")) {
    button.addEventListener("click", () => act(button.dataset.move).catch(failed));
  }
  for (const tab of document.querySelectorAll("[data-period]")) {
    tab.addEventListener("click", () => {
      period = tab.dataset.period;
      showBoard();
    });
  }
}

// ---------------- Start ----------------

async function start() {
  if (!inDiscord) {
    say("Open this from Discord: type /launch in a server channel.", true);
    return;
  }
  const { client_id } = await json("config");
  sdk = new DiscordSDK(client_id);
  await sdk.ready();
  const { code } = await sdk.commands.authorize({
    client_id,
    response_type: "code",
    state: "",
    prompt: "none",
    scope: ["identify"],
  });
  ({ access_token: token } = await json("token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  }));
  const auth = await sdk.commands.authenticate({ access_token: token });
  wireControls();
  const guild = sdk.guildId ? `?guild=${encodeURIComponent(sdk.guildId)}` : "";
  show(await json(`daily${guild}`));
  showMe(await json("me"));
  const { participants } = await sdk.commands.getInstanceConnectedParticipants();
  showPeople(participants, auth.user.id);
  sdk.subscribe("ACTIVITY_INSTANCE_PARTICIPANTS_UPDATE", (update) =>
    showPeople(update.participants, auth.user.id),
  );
  say(`Signed in as ${auth.user.global_name || auth.user.username}`);
}

function failed(error) {
  console.error(error);
  if (error instanceof Busy) {
    say("Lots of people are playing right now. Try again in a minute.", true);
  } else {
    say("Couldn't connect. Close the Activity and open it again.", true);
  }
}

start().catch(failed);
