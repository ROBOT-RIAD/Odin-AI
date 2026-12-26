const $ = (id) => document.getElementById(id);
const conversationKey = 'odin_conversation_id';
function createConversationId() {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();

  const bytes = new Uint8Array(16);
  if (typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes);
  } else {
    bytes.forEach((_, index) => {
      bytes[index] = Math.floor(Math.random() * 256);
    });
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;

  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

let conversationId = sessionStorage.getItem(conversationKey) || createConversationId();
let toastTimer;
sessionStorage.setItem(conversationKey, conversationId);

const toast = (message) => {
  const element = $('toast');
  element.textContent = message;
  element.classList.add('visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove('visible'), 3500);
};

const api = async (path, options = {}) => {
  const headers = options.body instanceof FormData
    ? { ...(options.headers || {}) }
    : { 'Content-Type': 'application/json', ...(options.headers || {}) };
  const response = await fetch(path, { ...options, headers });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  if (!response.ok) {
    const detail = data.detail;
    const message = Array.isArray(detail)
      ? detail.map((issue) => issue.msg || String(issue)).join(' ')
      : typeof detail === 'string' ? detail : 'The request could not be completed.';
    throw new Error(message);
  }
  return data;
};

function closeMobileNav() {
  document.body.classList.remove('nav-open');
  $('sidebar').classList.remove('open');
  $('menuToggle').setAttribute('aria-label', 'Open navigation');
}

function view(name) {
  const views = ['chat', 'docs', 'approval', 'admin'];
  const titles = {
    chat: 'Knowledge chat',
    docs: 'Documents',
    approval: 'Approvals',
    admin: 'Metrics',
  };
  views.forEach((item) => {
    $(`${item}View`).classList.toggle('hidden', item !== name);
    const tab = $(`${item}Tab`);
    const active = item === name;
    tab.classList.toggle('active', active);
    if (active) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  });
  $('heading').textContent = titles[name];
  closeMobileNav();
  if (name === 'docs') loadDocs();
  if (name === 'admin') loadMetrics();
  if (name === 'approval') loadApprovals();
}

function updateQuestionInput() {
  const field = $('question');
  $('charCount').textContent = `${field.value.length} / 2000`;
  field.style.height = 'auto';
  field.style.height = `${Math.min(field.scrollHeight, 150)}px`;
}

function addMessage(content, kind, sources = [], options = {}) {
  const chatView = $('chatView');
  chatView.classList.add('has-messages');

  const row = document.createElement('article');
  row.className = `message-row ${kind}${options.loading ? ' is-loading' : ''}`;
  if (options.loading) row.setAttribute('role', 'status');

  const avatar = document.createElement('span');
  avatar.className = 'message-avatar';
  avatar.setAttribute('aria-hidden', 'true');
  avatar.textContent = kind === 'user' ? 'YOU' : '✦';

  const body = document.createElement('div');
  body.className = 'message-body';
  const meta = document.createElement('p');
  meta.className = 'message-meta';
  meta.textContent = kind === 'user' ? 'You' : 'Odin';

  const bubble = document.createElement('div');
  bubble.className = 'message-bubble';
  bubble.textContent = content;
  body.append(meta, bubble);
  row.append(avatar, body);

  if (sources.length) {
    const sourceList = document.createElement('details');
    sourceList.className = 'sources';
    const summary = document.createElement('summary');
    summary.textContent = `Sources (${sources.length})`;
    sourceList.append(summary);
    sources.forEach((source) => {
      const item = document.createElement('div');
      item.className = 'source-item';
      const title = document.createElement('strong');
      title.textContent = `[${source.index}] ${source.title} · page ${source.page}`;
      const excerpt = document.createElement('span');
      excerpt.textContent = source.excerpt;
      item.append(title, excerpt);
      sourceList.append(item);
    });
    body.append(sourceList);

    const feedback = document.createElement('button');
    feedback.type = 'button';
    feedback.className = 'feedback-button';
    feedback.textContent = '👍 Helpful';
    feedback.addEventListener('click', async () => {
      feedback.disabled = true;
      try {
        await api('/api/feedback', {
          method: 'POST',
          body: JSON.stringify({ rating: 1 }),
        });
        feedback.textContent = 'Thanks for your feedback';
      } catch (error) {
        feedback.disabled = false;
        toast(error.message);
      }
    });
    body.append(feedback);
  }

  $('messages').append(row);
  $('messages').scrollTo({ top: $('messages').scrollHeight, behavior: 'smooth' });
  return { row, body, bubble };
}

async function sendMessage(question, showQuestion = true) {
  if (showQuestion) addMessage(question, 'user');
  $('sendButton').disabled = true;
  $('newChat').disabled = true;
  $('question').disabled = true;
  const pending = addMessage('Searching your workspace documents', 'assistant', [], { loading: true });

  try {
    const result = await api('/api/chat', {
      method: 'POST',
      body: JSON.stringify({ question, conversation_id: conversationId }),
    });
    pending.row.remove();
    const sources = Array.isArray(result.sources) ? result.sources : [];
    addMessage(result.answer || 'I could not find an answer in the available documents.', 'assistant', sources);
    if (result.status === 'pending_approval') {
      const review = document.createElement('button');
      review.type = 'button';
      review.className = 'retry-button';
      review.textContent = 'Review approval request';
      review.addEventListener('click', () => view('approval'));
      $('messages').lastElementChild.querySelector('.message-body').append(review);
    }
  } catch (error) {
    pending.row.classList.remove('is-loading');
    pending.bubble.classList.add('error-message');
    pending.bubble.textContent = `I couldn't get an answer. ${error.message}`;
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'retry-button';
    retry.textContent = 'Try again';
    retry.addEventListener('click', () => {
      pending.row.remove();
      sendMessage(question, false);
    });
    pending.body.append(retry);
  } finally {
    $('sendButton').disabled = false;
    $('newChat').disabled = false;
    $('question').disabled = false;
    $('question').focus();
  }
}

$('newChat').addEventListener('click', () => {
  conversationId = createConversationId();
  sessionStorage.setItem(conversationKey, conversationId);
  $('messages').replaceChildren();
  $('chatView').classList.remove('has-messages');
  $('question').value = '';
  updateQuestionInput();
  $('question').focus();
  toast('A fresh conversation is ready.');
});

$('menuToggle').addEventListener('click', () => {
  const open = $('sidebar').classList.toggle('open');
  document.body.classList.toggle('nav-open', open);
  $('menuToggle').setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
});
document.addEventListener('click', (event) => {
  if (document.body.classList.contains('nav-open')
      && !$('sidebar').contains(event.target)
      && !$('menuToggle').contains(event.target)) {
    closeMobileNav();
  }
});

$('chatTab').addEventListener('click', () => view('chat'));
$('docsTab').addEventListener('click', () => view('docs'));
$('approvalTab').addEventListener('click', () => view('approval'));
$('adminTab').addEventListener('click', () => view('admin'));
$('refreshApprovals').addEventListener('click', loadApprovals);

$('chatForm').addEventListener('submit', (event) => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question) {
    $('question').focus();
    return;
  }
  $('question').value = '';
  updateQuestionInput();
  sendMessage(question);
});
$('question').addEventListener('input', updateQuestionInput);
$('question').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('chatForm').requestSubmit();
  }
});
document.querySelectorAll('[data-q]').forEach((button) => {
  button.addEventListener('click', () => {
    $('question').value = button.dataset.q;
    updateQuestionInput();
    $('question').focus();
  });
});

async function loadDocs() {
  const root = $('docs');
  root.textContent = 'Loading documents...';
  try {
    const result = await api('/api/documents');
    root.replaceChildren();
    if (!result.documents.length) {
      root.textContent = 'No documents yet. Upload one above to get started.';
      return;
    }
    result.documents.forEach((doc) => {
      const row = document.createElement('article');
      row.className = 'document-row';
      const icon = document.createElement('span');
      icon.className = 'document-icon';
      icon.textContent = '▤';
      const title = document.createElement('strong');
      title.textContent = doc.title;
      const version = document.createElement('small');
      version.textContent = `Version ${doc.current_version}`;
      const status = document.createElement('span');
      status.className = `document-status ${String(doc.status).toLowerCase()}`;
      status.textContent = doc.status;
      const info = document.createElement('span');
      info.className = 'document-info';
      info.append(title, version);
      row.append(icon, info, status);
      root.append(row);
    });
  } catch (error) {
    root.textContent = `Couldn't load documents: ${error.message}`;
  }
}

async function loadMetrics() {
  try {
    $('metrics').textContent = JSON.stringify(await api('/api/admin/metrics'), null, 2);
    $('guardrailMetrics').textContent = JSON.stringify(await api('/api/admin/guardrails'), null, 2);
  } catch (error) {
    $('metrics').textContent = `Couldn't load metrics: ${error.message}`;
  }
}

$('uploadForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  const file = $('file').files[0];
  if (!file) return;
  if (file.size > 10485760) {
    toast('Maximum file size is 10 MB.');
    return;
  }

  const button = $('uploadForm').querySelector('button[type="submit"]');
  button.disabled = true;
  button.textContent = 'Uploading...';
  let uploadCreated = false;
  try {
    const form = new FormData();
    form.append('file', file);
    const uploaded = await api('/api/documents/uploads', { method: 'POST', body: form });
    uploadCreated = true;
    $('uploadForm').reset();
    toast('Upload received. Indexing the document...');
    await api('/api/documents/complete', {
      method: 'POST',
      body: JSON.stringify({ document_id: uploaded.document_id }),
    });
    toast('Document is ready to search.');
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = 'Upload document ';
    const arrow = document.createElement('span');
    arrow.setAttribute('aria-hidden', 'true');
    arrow.textContent = '→';
    button.append(arrow);
    if (uploadCreated) await loadDocs();
  }
});

async function loadApprovals() {
  const root = $('approvalList');
  root.textContent = 'Loading approvals...';
  try {
    const response = await api('/api/approvals');
    if (!Array.isArray(response.approvals)) {
      throw new Error('Approval list is missing from the response.');
    }
    const approvals = response.approvals;
    const pending = approvals.filter((item) => String(item.status).toLowerCase() === 'pending').length;
    $('approvalSummary').textContent = `${pending} pending · ${approvals.length} total`;
    root.replaceChildren();
    if (!approvals.length) {
      root.textContent = 'No approval requests yet.';
      return;
    }
    approvals.forEach((item) => {
      const card = document.createElement('article');
      card.className = 'approval-card';
      const header = document.createElement('div');
      header.className = 'approval-header';
      const title = document.createElement('strong');
      title.textContent = item.question;
      const badge = document.createElement('span');
      badge.className = `approval-status ${item.status}`;
      badge.textContent = item.status;
      header.append(title, badge);
      card.append(header);

      const meta = document.createElement('p');
      meta.textContent = `Requested by ${item.requester} · ${new Date(item.created_at).toLocaleString()}`;
      card.append(meta);

      if (String(item.status).toLowerCase() === 'pending') {
        const actions = document.createElement('div');
        actions.className = 'approval-actions';
        [['Approve', true], ['Reject', false]].forEach(([label, approve]) => {
          const button = document.createElement('button');
          button.type = 'button';
          button.className = approve ? 'approve-button' : 'reject-button';
          button.textContent = label;
          button.addEventListener('click', async () => {
            const verb = approve ? 'approve' : 'reject';
            if (!confirm(`Are you sure you want to ${verb} this request? No action will be executed.`)) return;
            button.disabled = true;
            try {
              const result = await api(`/api/approvals/${encodeURIComponent(item.id)}/decision`, {
                method: 'POST',
                body: JSON.stringify({ approve }),
              });
              toast(`Request ${result.status}. No action was executed.`);
              await loadApprovals();
            } catch (error) {
              toast(error.message);
              button.disabled = false;
            }
          });
          actions.append(button);
        });
        card.append(actions);
      } else {
        const reviewed = document.createElement('p');
        reviewed.textContent = `Reviewed by ${item.reviewer || 'unknown'} · No action executed`;
        card.append(reviewed);
      }
      root.append(card);
    });
  } catch (error) {
    root.textContent = `Couldn't load approvals: ${error.message}`;
  }
}

updateQuestionInput();
