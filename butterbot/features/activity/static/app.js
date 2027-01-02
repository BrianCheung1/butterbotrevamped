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
const signed = (n) => (n > 0 ? `+${number(n)}` : n < 0 ? `−${number(-n)}` : "±0");
const MOVE_NAMES = { h: "hit", s: "stand", d: "double", p: "split", f: "fold" };
const SUITS = ["♠", "♥", "♦", "♣"];
const SUIT_NAMES = { "♠": "spades", "♥": "hearts", "♦": "diamonds", "♣": "clubs" };
const calm = matchMedia("(prefers-reduced-motion: reduce)");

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

// The loading table: each step is ticked off as it's done.
function step(name) {
  let reached = false;
  for (const item of document.querySelectorAll("#steps li")) {
    const here = item.dataset.step === name;
    if (here) reached = true;
    item.classList.toggle("done", !reached);
    item.classList.toggle("now", here);
    if (here) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  }
}

// A problem before the table opens shows on the loading table, with a way to retry.
function loadFailed(text, retry = true) {
  $("loading").classList.add("stuck");
  $("load-error").textContent = text;
  $("load-error").hidden = false;
  $("retry").hidden = !retry;
}

class Busy extends Error {}
class Refused extends Error {}

let token = null;
let sdk = null;
let myId = null;
let period = "today";
let state = null;
let waiting = false;
let refusal = null; // why the last move was refused, shown until the next one
// The chips on the betting spot for the next deal, by value: none until you
// tap some. `odd` is what All in adds that no chip makes (a win can pay 15).
let stacked = { 500: 0, 100: 0, 25: 0, 10: 0 };
let odd = 0;
let clearedHand = null; // the finished hand Next hand swept off the table
let seen = new Set(); // cards already on the table, so only new ones are dealt in
let seenHand = null;
let shownChips = null;

async function json(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(api(path), { ...options, headers });
  if (response.status === 429) throw new Busy(path);
  if (response.status === 400) throw new Refused((await response.json()).error);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

// ---------------- Cards ----------------

// The game only deals ranks: each card gets a suit for looks, from where it
// sits, so everyone on today's deal sees the same one.
function suitOf(key, rank) {
  let hash = 7;
  for (const ch of `${key}:${rank}`) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return SUITS[hash % 4];
}

function card(rank, key, flip) {
  const el = document.createElement("div");
  el.className = "card";
  const face = document.createElement("div");
  face.className = "face";
  const back = document.createElement("div");
  back.className = "back";
  if (rank === "?") {
    el.classList.add("down");
    el.setAttribute("aria-label", "face-down card");
  } else {
    const suit = suitOf(key, rank);
    if (suit === "♥" || suit === "♦") el.classList.add("red");
    el.setAttribute("aria-label", `${rank} of ${SUIT_NAMES[suit]}`);
    for (const corner of ["tl", "br"]) {
      const index = document.createElement("span");
      index.className = `index ${corner}`;
      index.textContent = rank;
      const small = document.createElement("small");
      small.textContent = suit;
      index.append(small);
      face.append(index);
    }
    const pip = document.createElement("span");
    pip.className = "pip";
    pip.textContent = suit;
    face.append(pip);
    if (flip && !calm.matches) {
      // drawn face down, then turned over once it's on the page
      el.classList.add("down");
      requestAnimationFrame(() => requestAnimationFrame(() => el.classList.remove("down")));
    }
  }
  el.append(face, back);
  return el;
}

// Cards for one spot; a card not on the table before is dealt in, and a
// face-down card that's now shown turns over.
function drawCards(box, cards, where, hand) {
  let delay = 0;
  box.replaceChildren(
    ...cards.map((rank, i) => {
      const key = `${hand}:${where}:${i}`;
      const wasDown = seen.has(`${key}:?`);
      const isNew = !seen.has(key);
      seen.add(key);
      if (rank === "?") seen.add(`${key}:?`);
      const el = card(rank, key, wasDown && rank !== "?");
      if (isNew && !calm.matches) {
        el.classList.add("dealt");
        el.style.animationDelay = `${delay}ms`;
        delay += 110;
      }
      return el;
    }),
  );
}

// ---------------- The bet on the table ----------------

const CHIPS = [500, 100, 25, 10];
const MOST_SHOWN = 8; // a taller stack shows 8 chips and its count

const total = (counts) => CHIPS.reduce((sum, value) => sum + value * counts[value], 0);
const betTotal = () => total(stacked) + odd;

// An amount as the chips that make it up, biggest first, and what's left over.
function chipsFor(amount) {
  const counts = { 500: 0, 100: 0, 25: 0, 10: 0 };
  for (const value of CHIPS) {
    counts[value] = Math.floor(amount / value);
    amount -= counts[value] * value;
  }
  return { counts, left: amount };
}

function clearBet() {
  stacked = { 500: 0, 100: 0, 25: 0, 10: 0 };
  odd = 0;
}

// The betting spot: a stack for each chip value, smallest on the left like the
// tray below it, the top chip showing its value. While you bet, tapping a
// stack takes one chip of it back.
function showPile(counts, amount, live) {
  const stacks = [...CHIPS].reverse().filter((value) => counts[value] > 0).map((value) => {
    const stack = document.createElement(live ? "button" : "span");
    stack.className = "stack-of";
    stack.dataset.value = value;
    const shown = Math.min(counts[value], MOST_SHOWN);
    stack.style.setProperty("--shown", shown);
    for (let i = 0; i < shown; i++) {
      const chip = document.createElement("span");
      chip.className = `chip c${value}`;
      chip.style.setProperty("--i", i);
      if (i === shown - 1) {
        chip.classList.add("top");
        chip.textContent = value;
      }
      stack.append(chip);
    }
    if (counts[value] > 1) {
      const count = document.createElement("span");
      count.className = "count";
      count.textContent = `×${counts[value]}`;
      stack.append(count);
    }
    if (live) {
      stack.type = "button";
      stack.disabled = waiting;
      stack.setAttribute("aria-label", `Take back a ${value} chip (${counts[value]} on the table)`);
    }
    return stack;
  });
  const pile = $("pile");
  pile.replaceChildren(...stacks);
  pile.classList.toggle("empty", !stacks.length);
  const staked = $("staked");
  staked.textContent = amount ? number(amount) : "Tap chips to bet";
  staked.classList.toggle("empty", !amount);
}

// A chip slides from one place to another: the tray to the betting spot, or back.
function fly(from, to) {
  if (calm.matches || !to) return;
  // from a stack on the table, the chip on top leaves
  const source = from.matches(".chip") ? from : [...from.querySelectorAll(".chip")].at(-1);
  const start = source.getBoundingClientRect();
  const end = to.getBoundingClientRect();
  const chip = source.cloneNode(true);
  chip.className = chip.className.replace(/\bchip\b/, "chip flying");
  // only a picture in flight: not a chip the page counts or a button to press
  for (const name of ["id", "style", "data-chip", "type"]) chip.removeAttribute(name);
  chip.setAttribute("aria-hidden", "true");
  chip.tabIndex = -1;
  Object.assign(chip.style, {
    left: `${start.left}px`,
    top: `${start.top}px`,
    width: `${start.width}px`,
    height: `${start.height}px`,
  });
  document.body.append(chip);
  const dx = end.left + end.width / 2 - (start.left + start.width / 2);
  const dy = end.top + end.height / 2 - (start.top + start.height / 2);
  chip
    .animate(
      [
        { transform: "translate(0, 0) scale(1)" },
        { transform: `translate(${dx * 0.55}px, ${dy * 0.55 - 40}px) scale(.95)`, offset: 0.6 },
        { transform: `translate(${dx}px, ${dy}px) scale(.82)` },
      ],
      { duration: 380, easing: "cubic-bezier(.3, .6, .35, 1)" },
    )
    .finished.then(() => chip.remove(), () => chip.remove());
}

// ---------------- The run ----------------

function tickChips(to) {
  const el = $("chips");
  const from = shownChips ?? to;
  shownChips = to;
  if (from === to || calm.matches) {
    el.textContent = number(to);
    return;
  }
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - start) / 600);
    el.textContent = number(Math.round(from + (to - from) * (1 - (1 - t) ** 3)));
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function showPips(run) {
  const played = run.phase === "done" ? run.hand : run.hand - 1;
  $("pips").replaceChildren(
    ...Array.from({ length: run.hands }, (_, i) => {
      const pip = document.createElement("li");
      if (i < played) pip.className = "played";
      else if (i === played && run.phase !== "done") pip.className = "now";
      pip.setAttribute("aria-label", `Hand ${i + 1}${i < played ? ", played" : ""}`);
      return pip;
    }),
  );
}

function showHands(run) {
  // the hand on the table: the one in play, or the one just finished (until
  // Next hand sweeps it off)
  const table = reviewing(run) || run.phase !== "bet" ? run.table : null;
  const handNo = run.phase === "bet" ? run.hand - 1 : run.hand;
  if (handNo !== seenHand) {
    seen = new Set();
    seenHand = handNo;
  }
  if (!table) {
    // an empty table: where the dealer's cards and yours will land
    const slots = () => [0, 1].map(() => Object.assign(document.createElement("div"), { className: "slot" }));
    $("dealer").replaceChildren(...slots());
    $("dealer-value").textContent = "";
    const spot = document.createElement("div");
    spot.className = "hand";
    const cards = document.createElement("div");
    cards.className = "cards";
    cards.append(...slots());
    spot.append(cards);
    $("hands").replaceChildren(spot);
    return;
  }
  drawCards($("dealer"), table.dealer, "dealer", handNo);
  const total = $("dealer-value");
  total.replaceChildren();
  if (table.dealer_value !== null) {
    total.textContent = table.dealer_value;
    if (table.dealer_value > 21) {
      const bust = document.createElement("span");
      bust.className = "bust";
      bust.textContent = "bust";
      total.append(bust);
    }
  }
  $("hands").replaceChildren(
    ...table.hands.map((hand, i) => {
      const spot = document.createElement("div");
      spot.className = hand.active ? "hand active" : "hand";
      const cards = document.createElement("div");
      cards.className = "cards";
      drawCards(cards, hand.cards, `you${i}`, handNo);
      const line = document.createElement("p");
      line.className = "line";
      const value = document.createElement("b");
      value.textContent = hand.value;
      const stake = document.createElement("span");
      stake.textContent = `bet ${number(hand.bet)}`;
      line.append(value, stake);
      if (hand.result) {
        const result = document.createElement("span");
        result.className = `result ${hand.net > 0 ? "win" : hand.net < 0 ? "lose" : ""}`;
        result.textContent = signed(hand.net);
        line.append(result);
      }
      spot.append(cards, line);
      return spot;
    }),
  );
}

// "Won! 🎉" -> "Won": the page shows the words without the emoji.
const plain = (text) => text.replace(/[^\p{L}\p{N} -]/gu, "").replace(/\s+/g, " ").trim();

function showOutcome(run) {
  const outcome = $("outcome");
  outcome.className = "outcome";
  if (refusal) {
    outcome.textContent = refusal;
    outcome.classList.add("error");
    return;
  }
  const net = run.table && (reviewing(run) || run.phase !== "bet") ? run.table.net : null;
  if (net === null) {
    outcome.textContent = "";
    return;
  }
  const words = run.table.hands.map((h) => h.result).filter(Boolean);
  const said = words.length === 1 ? plain(words[0]) : net > 0 ? "Won" : net < 0 ? "Lost" : "Push";
  outcome.textContent = said;
  if (net !== 0) {
    const amount = document.createElement("span");
    amount.className = "amount";
    amount.textContent = signed(net);
    outcome.append(" ", amount);
  }
  outcome.classList.add(net > 0 ? "win" : net < 0 ? "lose" : "push");
}

// A finished hand stays on the table, with its result, until Next hand.
const reviewing = (run) => run.phase === "bet" && !!run.table && clearedHand !== run.hand;

function showRail(run) {
  const phase = run.phase;
  const review = reviewing(run);
  $("bet").hidden = phase !== "bet" || review;
  $("next").hidden = !review;
  $("moves").hidden = phase !== "play";
  $("finished").hidden = phase !== "done";
  $("spot").hidden = phase === "done" || review;
  if (phase === "play" && run.table) {
    const staked = run.table.hands.reduce((sum, hand) => sum + hand.bet, 0);
    showPile(chipsFor(staked).counts, staked, false);
  }
  if (phase === "bet" && !review) {
    if (betTotal() > run.chips) clearBet();
    const amount = betTotal();
    showPile(stacked, amount, true);
    const deal = $("deal");
    deal.textContent = amount ? `Deal ${number(amount)}` : "Deal";
    deal.disabled = waiting || amount < run.min_bet;
    for (const chip of document.querySelectorAll("[data-chip]")) {
      chip.disabled = waiting || amount + Number(chip.dataset.chip) > run.chips;
    }
    $("all-in").disabled = waiting || amount === run.chips;
    $("clear").disabled = waiting || amount === 0;
  }
  if (review) {
    $("next-hand").disabled = waiting;
    $("next-hand").textContent = `Next hand (${run.hand} of ${run.hands})`;
  }
  for (const button of $("moves").querySelectorAll("button")) {
    button.disabled = waiting || !run.can[MOVE_NAMES[button.dataset.move]];
  }
  if (phase === "done") {
    const mine = state.boards.today.find((row) => row.you);
    const chips = document.createElement("b");
    chips.textContent = `${number(run.chips)} chips`;
    const place = mine ? `, #${mine.place} today` : "";
    $("finished").replaceChildren(
      "Finished with ",
      chips,
      ` (${signed(run.chips - run.start)})${place}. New cards at ${nextDeal()}.`,
    );
  }
}

function showRun(run) {
  showPips(run);
  tickChips(run.chips);
  showHands(run);
  showOutcome(run);
  showRail(run);
  $("game").hidden = false;
  $("rules").hidden = false;
}

// ---------------- Boards ----------------

function boardRow(row) {
  const item = document.createElement("li");
  if (row.place <= 3) item.classList.add(`top${row.place}`);
  if (row.you) item.classList.add("you");
  const place = document.createElement("span");
  place.className = "place";
  place.textContent = `${row.place}.`;
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = row.name;
  const score = document.createElement("span");
  score.className = "score";
  score.textContent = number(row.score);
  if (period === "week") {
    const days = document.createElement("span");
    days.className = "days";
    days.textContent = row.days === 1 ? "1 day" : `${row.days} days`;
    score.append(days);
  }
  item.append(place, name, score);
  return item;
}

function showBoard() {
  const rows = state.boards[period];
  const where = state.server ? "This server" : "Everyone";
  const what = period === "week" ? "chips added up since Monday" : "chips at the end of today's run";
  let note = `${where}: ${what}.`;
  if (state.streak > 1) note += ` You've played ${state.streak} days in a row.`;
  $("board-note").textContent = note;
  for (const tab of document.querySelectorAll("[data-period]")) {
    tab.setAttribute("aria-selected", String(tab.dataset.period === period));
  }
  if (rows.length) {
    $("board").replaceChildren(...rows.map(boardRow));
  } else {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent =
      period === "today" ? "Nobody has finished today's run yet. Be first." : "No runs this week yet.";
    $("board").replaceChildren(empty);
  }
  $("boards").hidden = false;
}

function showPeople(participants) {
  $("people").replaceChildren(
    ...participants.map((p) => {
      const item = document.createElement("li");
      item.textContent = p.nickname || p.global_name || p.username;
      if (p.id === myId) item.classList.add("you");
      return item;
    }),
  );
  $("here").hidden = participants.length === 0;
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
  showRail(state.run);
  try {
    const body = { action, guild: sdk.guildId, channel: sdk.channelId };
    state = await json("blackjack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (action.startsWith("b:")) clearBet(); // the next hand's bet starts empty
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
    act(`b:${betTotal()}`).catch(failed);
  });
  const redraw = () => setTimeout(() => showRail(state.run), calm.matches ? 0 : 340);
  for (const chip of document.querySelectorAll("[data-chip]")) {
    chip.addEventListener("click", () => {
      const value = Number(chip.dataset.chip);
      if (betTotal() + value > state.run.chips) return;
      stacked[value] += 1;
      fly(chip, $("pile"));
      redraw();
    });
  }
  // a tap on a stack on the table sends one of its chips back to the tray
  $("pile").addEventListener("click", (event) => {
    const stack = event.target.closest("button.stack-of");
    if (!stack || waiting) return;
    const value = Number(stack.dataset.value);
    if (!stacked[value]) return;
    fly(stack, document.querySelector(`[data-chip="${value}"]`));
    stacked[value] -= 1;
    if (!total(stacked)) odd = 0;
    showRail(state.run);
  });
  $("all-in").addEventListener("click", () => {
    const all = chipsFor(state.run.chips);
    stacked = all.counts;
    odd = all.left;
    for (const chip of document.querySelectorAll("[data-chip]")) fly(chip, $("pile"));
    redraw();
  });
  $("clear").addEventListener("click", () => {
    for (const stack of $("pile").querySelectorAll(".stack-of")) {
      fly(stack, document.querySelector(`[data-chip="${stack.dataset.value}"]`));
    }
    clearBet();
    showRail(state.run);
  });
  // Next hand sweeps the finished hand off the felt, then the chips come back
  $("next-hand").addEventListener("click", () => {
    const sweep = calm.matches ? 0 : 280;
    for (const el of [$("dealer"), $("hands"), $("outcome"), $("dealer-value")]) el.classList.add("sweep");
    setTimeout(() => {
      for (const el of document.querySelectorAll(".sweep")) el.classList.remove("sweep");
      clearedHand = state.run.hand;
      showRun(state.run);
    }, sweep);
  });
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

// ---------------- The small view ----------------

// Discord's layout: 0 is the full Activity, 1 a corner window (picture in
// picture), 2 a tile in a call's grid. Anything but full, or a very short
// window, shows only the felt.
let layoutMode = 0;
function fitView() {
  document.body.classList.toggle("mini", layoutMode !== 0 || innerHeight < 480);
}
addEventListener("resize", fitView);

function watchLayout(sdk) {
  // An older client without layouts refuses: the window size still counts.
  try {
    Promise.resolve(
      sdk.subscribe("ACTIVITY_LAYOUT_MODE_UPDATE", (update) => {
        layoutMode = update.layout_mode;
        fitView();
      }),
    ).catch(() => {});
  } catch {
    // no subscribe at all
  }
}

// ---------------- Start ----------------

async function start() {
  if (!inDiscord) {
    step("discord");
    loadFailed("Open this from Discord: type /games in a server channel.", false);
    return;
  }
  step("discord");
  const { client_id } = await json("config");
  sdk = new DiscordSDK(client_id);
  await sdk.ready();
  step("sign-in");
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
  myId = auth.user.id;
  wireControls();
  step("deal");
  const guild = sdk.guildId ? `?guild=${encodeURIComponent(sdk.guildId)}` : "";
  show(await json(`daily${guild}`));
  $("loading").hidden = true;
  const { participants } = await sdk.commands.getInstanceConnectedParticipants();
  showPeople(participants);
  sdk.subscribe("ACTIVITY_INSTANCE_PARTICIPANTS_UPDATE", (update) =>
    showPeople(update.participants),
  );
  watchLayout(sdk);
  say(`Signed in as ${auth.user.global_name || auth.user.username}`);
}

function failed(error) {
  console.error(error);
  const text =
    error instanceof Busy
      ? "Lots of people are playing right now. Try again in a minute."
      : "Couldn't connect. Try again, or close the Activity and open it again.";
  if ($("loading").hidden) say(text, true);
  else loadFailed(text);
}

$("retry").addEventListener("click", () => location.reload());

fitView();
start().catch(failed);
