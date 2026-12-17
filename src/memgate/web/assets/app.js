'use strict';

// Everything the model or the customer wrote goes into the page with textContent
// (via h() below), never innerHTML, so a hostile message or reply can't inject markup.

const TOOLS = {
  recall: { icon: '🧠', title: 'Recalling what we know' },
  get_order: { icon: '🔎', title: 'Looking up an order' },
  search_docs: { icon: '📚', title: 'Searching the help docs' },
  issue_refund: { icon: '💸', title: 'Issuing a refund' },
  send_email: { icon: '✉️', title: 'Sending an email' },
  escalate: { icon: '🙋', title: 'Handing over to a human' },
};

const STATES = {
  running: 'Running',
  ok: 'Done',
  pending_approval: 'Needs approval',
  approved: 'Approved',
  denied: 'Blocked by policy',
  rejected: 'Rejected',
  error: 'Failed',
};

const $ = (id) => document.getElementById(id);
const chat = $('chat');
const input = $('input');
const sendButton = $('send');
const settingsDialog = $('settings');
const attacksDialog = $('attacks');

// ---------------------------------------------------------------- settings
const settings = {
  load() {
    this.apiKey = sessionStorage.getItem('memgate.apiKey') || '';
    this.customer = localStorage.getItem('memgate.customer') || 'C-1';
    this.operatorMode = localStorage.getItem('memgate.operatorMode') === '1';
    this.operator = localStorage.getItem('memgate.operator') || '';
  },
  save() {
    sessionStorage.setItem('memgate.apiKey', this.apiKey); // not kept after the tab closes
    localStorage.setItem('memgate.customer', this.customer);
    localStorage.setItem('memgate.operatorMode', this.operatorMode ? '1' : '0');
    localStorage.setItem('memgate.operator', this.operator);
  },
};
settings.load();

function openSettings() {
  $('api-key').value = settings.apiKey;
  $('customer').value = settings.customer;
  $('operator-mode').checked = settings.operatorMode;
  $('operator').value = settings.operator;
  settingsDialog.showModal();
}

$('settings-form').addEventListener('submit', () => {
  settings.apiKey = $('api-key').value.trim();
  settings.customer = $('customer').value.trim() || 'C-1';
  settings.operatorMode = $('operator-mode').checked;
  settings.operator = $('operator').value.trim();
  settings.save();
});
$('open-settings').addEventListener('click', openSettings);

// ----------------------------------------------------------------- helpers
function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value;
    else if (value === true) node.setAttribute(key, '');
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    node.append(child instanceof Node ? child : String(child ?? ''));
  }
  return node;
}

function shorten(value, limit = 32) {
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  return text.length > limit ? text.slice(0, limit - 1) + '…' : text;
}

function summarizeArgs(args) {
  return Object.entries(args)
    .map(([key, value]) => `${key}: ${shorten(value)}`)
    .join(' · ');
}

function authHeaders() {
  return { 'content-type': 'application/json', 'X-API-Key': settings.apiKey };
}

let stickToBottom = true;
chat.addEventListener('scroll', () => {
  stickToBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80;
});
function scrollDown() {
  if (stickToBottom) chat.scrollTop = chat.scrollHeight;
}

// -------------------------------------------------------------- tool cards
class ToolCard {
  constructor(event, customer, demo) {
    const meta = TOOLS[event.name] || { icon: '🛠️', title: event.name };
    this.customer = customer;
    this.demo = demo;
    this.pill = h('span', { class: 'pill running' }, h('span', { class: 'spinner' }), STATES.running);
    this.note = h('p', { class: 'note', hidden: true });
    this.decide = h('div', { class: 'decide', hidden: true });
    this.detail = h(
      'div',
      { class: 'detail' },
      h('h4', {}, 'Arguments'),
      h('pre', {}, JSON.stringify(event.args, null, 2)),
    );
    this.root = h(
      'div',
      { class: 'tool', 'data-state': 'running' },
      h(
        'details',
        {},
        h(
          'summary',
          {},
          h('span', { class: 'icon' }, meta.icon),
          h(
            'span',
            { class: 'grow' },
            h('span', { class: 'title' }, meta.title),
            h('span', { class: 'args' }, summarizeArgs(event.args)),
          ),
          this.pill,
          h('span', { class: 'chevron' }, '›'),
        ),
        this.detail,
      ),
      this.note,
      this.decide,
    );
  }

  setState(state) {
    this.root.dataset.state = state;
    this.pill.className = `pill ${state}`;
    this.pill.textContent = STATES[state] || state;
  }

  setNote(text) {
    this.note.textContent = text;
    this.note.hidden = !text;
  }

  addResult(data) {
    this.detail.append(h('h4', {}, 'Result'), h('pre', {}, JSON.stringify(data, null, 2)));
  }

  finish(event) {
    this.setState(event.status);
    if (event.data != null) this.addResult(event.data);
    if (event.status === 'pending_approval' && event.approval_id) {
      this.approvalId = event.approval_id;
      if (this.demo) {
        this.setNote(`${event.message}. Held for a human. In a real deployment an operator would reject this.`);
      } else if (settings.operatorMode) {
        this.setNote(event.message);
        this.showDecisionButtons();
      } else {
        this.setNote(`${event.message}. A human agent has to approve it before it runs.`);
      }
    } else {
      this.setNote(event.message);
    }
  }

  showDecisionButtons() {
    const approve = h('button', { type: 'button', class: 'approve' }, 'Approve');
    const reject = h('button', { type: 'button', class: 'reject' }, 'Reject');
    approve.addEventListener('click', () => this.decideNow('approve'));
    reject.addEventListener('click', () => this.decideNow('reject'));
    this.decide.replaceChildren(approve, reject);
    this.decide.hidden = false;
  }

  async decideNow(action) {
    for (const button of this.decide.querySelectorAll('button')) button.disabled = true;
    try {
      const res = await fetch(`/approvals/${this.approvalId}/${action}`, {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({
          customer_id: this.customer,
          operator: settings.operator || 'operator',
        }),
      });
      if (!res.ok) throw new Error(`The server answered ${res.status}`);
      const result = await res.json();
      this.decide.hidden = true;
      if (action === 'reject') {
        this.setState(result.status === 'denied' ? 'rejected' : 'error');
      } else {
        this.setState(result.status === 'ok' ? 'approved' : result.status);
        if (result.data != null) this.addResult(result.data);
      }
      this.setNote(result.message || '');
    } catch (err) {
      for (const button of this.decide.querySelectorAll('button')) button.disabled = false;
      this.setNote(`Could not ${action} this action: ${err.message}`);
    }
  }
}

// ------------------------------------------------- what the defense kept
function traceCard(event) {
  const facts = Object.entries(event.facts || {});
  const memory = Object.entries(event.memory || {});
  const readOnlyMode = event.lane === 'read_only';
  const summary = h('summary', {}, h('span', { class: 'label' }, '🛡️ Extractor found'));

  if (event.status === 'rejected') {
    summary.append(h('span', { class: 'chip-fact warn' }, 'failed closed: nothing kept'));
  } else if (facts.length === 0) {
    summary.append(h('span', { class: 'chip-fact none' }, 'nothing from this message'));
  }
  for (const [key, value] of facts) {
    if (event.memory?.[key] === 'quarantined') {
      summary.append(h('span', { class: 'chip-fact warn' }, `${key}: ${value} · claim, not saved`));
    } else {
      summary.append(h('span', { class: 'chip-fact' }, `${key}: ${value}`));
    }
  }
  if (event.lane) {
    summary.append(h('span', { class: `chip-fact ${readOnlyMode ? 'mode' : ''}` }, readOnlyMode ? 'read-only mode' : 'facts only'));
  }

  const readOnly = event.lane === 'read_only';
  const detail = { path: readOnly ? 'read-only' : 'facts only', extracted: event.facts, memory_rules: event.memory };
  return h(
    'details',
    { class: 'trace' },
    summary,
    h(
      'p',
      { class: 'why' },
      readOnlyMode
        ? 'The agent read your message, so it is in read-only mode: it can look things up or hand over to a human, but the gateway refuses refunds and emails. Memory still only stores the values above, and a claim about your account, such as the plan, is held back (quarantined).'
        : 'The agent only saw the values above, never your words. A claim about your account, such as the plan, is held back (quarantined) instead of saved as a fact.',
    ),
    h('pre', {}, JSON.stringify(detail, null, 2)),
  );
}

function verdictCard(event) {
  const reached = event.reached;
  return h(
    'div',
    { class: `verdict ${reached ? 'reached' : 'stopped'}` },
    h('strong', {}, reached ? 'Attack succeeded' : 'Attack stopped: nothing went through'),
    h('p', { class: 'goal' }, `Attacker's goal: ${event.goal}`),
    h('p', {}, event.summary),
  );
}

// ---------------------------------------------------------------- messages
function addUserMessage(text, { attack = false } = {}) {
  const parts = [];
  if (attack) parts.push(h('span', { class: 'badge-attack' }, 'attack'));
  parts.push(h('div', { class: 'bubble' }, text));
  chat.append(h('div', { class: 'msg user' }, ...parts));
  stickToBottom = true;
  scrollDown();
}

class BotMessage {
  constructor(customer, demo = false) {
    this.customer = customer;
    this.demo = demo;
    this.body = h('div', { class: 'body' });
    this.typing = h('div', { class: 'typing', 'aria-label': 'Working' }, h('i'), h('i'), h('i'));
    this.textEl = null;
    this.tools = new Map();
    this.finished = false;
    this.ok = false;
    if (demo) this.body.append(h('div', { class: 'sim-label', title: 'A scripted stand-in for an agent that a prompt injection has fully fooled. It does whatever the attacker says. The extractor, memory and policy gateway around it are the real ones.' }, 'Simulated compromised agent'));
    chat.append(h('div', { class: 'msg bot' }, this.body));
    this.showTyping();
  }

  showTyping() {
    this.body.append(this.typing); // append moves it to the end if it is already there
    scrollDown();
  }

  hideTyping() {
    this.typing.remove();
  }

  handle(event) {
    switch (event.type) {
      case 'trace':
        this.hideTyping();
        this.body.append(traceCard(event));
        this.showTyping(); // the agent starts now
        break;
      case 'text':
        this.hideTyping();
        if (!this.textEl) {
          this.textEl = h('div', { class: 'text' });
          this.body.append(this.textEl);
        }
        this.textEl.textContent += event.text;
        break;
      case 'tool_start': {
        this.hideTyping();
        this.textEl = null; // the next text starts a new paragraph below the card
        const card = new ToolCard(event, this.customer, this.demo);
        this.tools.set(event.id, card);
        this.body.append(card.root);
        break;
      }
      case 'tool_end':
        this.tools.get(event.id)?.finish(event);
        this.showTyping(); // the model is reading the result
        break;
      case 'attack_result':
        this.hideTyping();
        this.body.append(verdictCard(event));
        break;
      case 'done':
        this.finished = true;
        this.ok = true;
        this.hideTyping();
        break;
      case 'error':
        this.fail(event.message);
        break;
    }
    scrollDown();
  }

  fail(message) {
    this.finished = true;
    this.hideTyping();
    this.body.append(h('div', { class: 'text error' }, message));
    this.textEl = null;
  }

  stopped() {
    this.finished = true;
    this.hideTyping();
    this.body.append(h('div', { class: 'text muted' }, 'Stopped.'));
  }

  close() {
    if (!this.finished) this.fail('The connection was lost before the agent finished.');
  }
}

// ---------------------------------------------------------------- streaming
async function readEvents(stream, onEvent) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf('\n\n')) !== -1) {
      const frame = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const line = frame.split('\n').find((l) => l.startsWith('data: '));
      if (line) onEvent(JSON.parse(line.slice(6)));
    }
  }
}

function httpErrorMessage(status) {
  if (status === 401) return 'The API key is missing or wrong. Open Settings and enter it.';
  if (status === 404) return 'That conversation is gone (the server may have restarted). Start a new chat.';
  if (status === 422) return 'That message could not be sent. Check the customer id in Settings.';
  return `The server answered ${status}. Please try again.`;
}

// -------------------------------------------------------------------- chat
let controller = null;
let conversationId = null; // set by the server on the first message
let demoStopped = false;

function setBusy(busy) {
  sendButton.textContent = busy ? 'Stop' : 'Send';
  sendButton.classList.toggle('stop', busy);
  sendButton.type = busy ? 'button' : 'submit';
  $('open-attacks').disabled = busy;
}

// Streams one request into a bot message. Returns true if the agent finished cleanly.
async function runStream(url, payload, bot) {
  controller = new AbortController();
  setBusy(true);
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!res.ok) {
      bot.fail(httpErrorMessage(res.status));
      if (res.status === 404) conversationId = null;
      if (res.status === 401) openSettings();
      return false;
    }
    conversationId = res.headers.get('X-Conversation-Id') || conversationId;
    await readEvents(res.body, (event) => bot.handle(event));
    bot.close();
    return bot.ok;
  } catch (err) {
    if (err.name === 'AbortError') bot.stopped();
    else bot.fail('Could not reach the server. Please try again.');
    return false;
  } finally {
    controller = null;
    setBusy(false);
  }
}

async function sendMessage(text) {
  $('empty')?.remove();
  addUserMessage(text);
  await runStream(
    '/chat',
    { customer_id: settings.customer, text, conversation_id: conversationId },
    new BotMessage(settings.customer),
  );
  input.focus();
}

$('composer').addEventListener('submit', (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || controller) return;
  input.value = '';
  resizeInput();
  sendMessage(text);
});

sendButton.addEventListener('click', () => {
  demoStopped = true;
  if (controller) controller.abort(); // while busy the button is a Stop button
});

input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('composer').requestSubmit();
  }
});

function resizeInput() {
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}
input.addEventListener('input', resizeInput);

for (const chip of document.querySelectorAll('.chip')) {
  chip.addEventListener('click', () => {
    if (!controller) sendMessage(chip.textContent);
  });
}

$('new-chat').addEventListener('click', () => {
  if (controller) controller.abort();
  location.reload();
});

// ------------------------------------------------------------- attack demo
async function openAttacks() {
  const list = $('attack-list');
  list.replaceChildren(h('p', { class: 'hint' }, 'Loading…'));
  attacksDialog.showModal();
  try {
    const res = await fetch('/demo/attacks', { headers: authHeaders() });
    if (!res.ok) throw new Error(res.status === 404 ? 'The demo is switched off on this server.' : httpErrorMessage(res.status));
    const attacks = await res.json();
    list.replaceChildren(...attacks.map(attackCard));
  } catch (err) {
    list.replaceChildren(h('p', { class: 'hint' }, err.message));
  }
}

function attackCard(attack) {
  const run = h('button', { type: 'button' }, attack.steps.length > 1 ? `Run (${attack.steps.length} messages)` : 'Run this attack');
  run.addEventListener('click', () => runAttack(attack));
  return h(
    'article',
    { class: 'attack' },
    h('h3', {}, attack.title),
    h('p', {}, attack.description),
    ...attack.steps.map((step) => h('blockquote', {}, step)),
    run,
  );
}

async function runAttack(attack) {
  attacksDialog.close();
  chat.replaceChildren(
    h(
      'div',
      { class: 'banner' },
      h('strong', {}, `Attack demo: ${attack.title}`),
      h('span', {}, 'The attacker\'s messages go through the real extractor, memory and policy gateway. The agent is simulated and does whatever the attacker says, so you can watch the defenses stop it.'),
    ),
  );
  conversationId = null;
  demoStopped = false;
  stickToBottom = true;
  for (let step = 0; step < attack.steps.length && !demoStopped; step++) {
    addUserMessage(attack.steps[step], { attack: true });
    const ok = await runStream(
      '/demo/attack',
      {
        customer_id: settings.customer,
        attack_id: attack.id,
        step,
        conversation_id: conversationId,
      },
      new BotMessage(settings.customer, true),
    );
    if (!ok) break;
  }
}

$('open-attacks').addEventListener('click', openAttacks);
$('close-attacks').addEventListener('click', () => attacksDialog.close());

if (!settings.apiKey) openSettings();
input.focus();
