const STATE_KEY = "ch-flashcard-state-v1";
// Kept apart from the study state, so resetting progress never deletes reports.
const REPORTS_KEY = "ch-flashcard-reports-v1";
const REPORT_ISSUE_URL = "https://github.com/liveasadodo/ch-flashcard/issues/new";
// scripts/meaning_reports.py finds report issues by this title.
const REPORT_TITLE = "[flashcard-report]";
// GitHub rejects longer addresses; the remaining reports go into the next issue.
const MAX_ISSUE_URL_LENGTH = 6000;

// How many words that are not yet known are in the deck at any time.
const UNLEARNED_WORDS = 50;

const DIRECTIONS = {
  "zh-ja": { short: "中 → 日", label: "中国語 → 意味" },
  "ja-zh": { short: "日 → 中", label: "意味 → 中国語" },
};

const elements = {
  search: document.querySelector("#search-input-inline"),
  level: document.querySelector("#level-select-inline"),
  position: document.querySelector("#position-label"),
  direction: document.querySelector("#direction-button"),
  progress: document.querySelector("#progress-label"),
  progressBar: document.querySelector("#progress-bar"),
  card: document.querySelector("#card"),
  cardFront: document.querySelector("#card-front"),
  empty: document.querySelector("#empty-state"),
  chinese: document.querySelector("#card-chinese"),
  backChinese: document.querySelector("#card-back-chinese"),
  partOfSpeech: document.querySelector("#card-part-of-speech"),
  cardLevel: document.querySelector("#card-level"),
  pinyinBlock: document.querySelector("#pinyin-block"),
  pinyin: document.querySelector("#card-pinyin"),
  speakWord: document.querySelector("#speak-word"),
  frontMeaningBlock: document.querySelector("#front-meaning-block"),
  frontMeaning: document.querySelector("#front-meaning"),
  frontExamplesBlock: document.querySelector("#front-examples-block"),
  frontExamples: document.querySelector("#front-examples"),
  writing: document.querySelector("#writing"),
  writingText: document.querySelector("#writing-text"),
  sketch: document.querySelector("#sketch"),
  sketchCanvas: document.querySelector("#sketch-canvas"),
  sketchUndo: document.querySelector("#sketch-undo"),
  sketchClear: document.querySelector("#sketch-clear"),
  back: document.querySelector("#card-back"),
  meaningBlock: document.querySelector("#meaning-block"),
  meaning: document.querySelector("#card-meaning"),
  otherMeaningBlock: document.querySelector("#other-meaning-block"),
  otherMeaning: document.querySelector("#card-other-meaning"),
  examplesBlock: document.querySelector("#examples-block"),
  examples: document.querySelector("#card-examples"),
  otherExamplesBlock: document.querySelector("#other-examples-block"),
  otherExamples: document.querySelector("#card-other-examples"),
  previous: document.querySelector("#previous-button"),
  next: document.querySelector("#next-button"),
  reveal: document.querySelector("#reveal-button"),
  known: document.querySelector("#known-button"),
  shuffle: document.querySelector("#shuffle-button"),
  reset: document.querySelector("#reset-button"),
  status: document.querySelector("#status"),
  reportButtons: document.querySelectorAll(".report-button"),
  reportDialog: document.querySelector("#report-dialog"),
  reportForm: document.querySelector("#report-form"),
  reportTitle: document.querySelector("#report-title"),
  reportCorrection: document.querySelector("#report-correction"),
  reportNote: document.querySelector("#report-note"),
  reportDelete: document.querySelector("#report-delete"),
  reportCancel: document.querySelector("#report-cancel"),
  sendReports: document.querySelector("#send-reports"),
  sentDialog: document.querySelector("#sent-dialog"),
  sentYes: document.querySelector("#sent-yes"),
  sentNo: document.querySelector("#sent-no"),
};

let vocabulary = [];
let filtered = [];
let currentIndex = 0;
let revealed = false;
let state = loadState();
let reports = loadReports();
let editedReport = null;
let openedReports = [];

// Strokes are kept as points so that the drawing survives a change of the canvas size.
// Their coordinates belong to a canvas of the stored width and height.
let sketch = { strokes: [], width: 0, height: 0 };
let activeStroke = null;
let writingCard = "";
let pressedInWriting = false;

const canSpeak = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
// Kept in a variable because some browsers drop events of a garbage-collected utterance.
let currentSpeech = null;

function loadState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STATE_KEY));
    if (!saved) return { ratings: {}, index: 0, level: "" };
    if (!saved.ratings) saved.ratings = {};
    return saved;
  } catch {
    return { ratings: {}, index: 0, level: "" };
  }
}

function isReverse() {
  return state.direction === "ja-zh";
}

// Each direction has its own ratings and position. Chinese to Japanese keeps using the
// top level of the state, where progress was saved before the other direction existed.
function getProgress() {
  if (!isReverse()) return state;
  if (!state.reverse) state.reverse = {};
  if (!state.reverse.ratings) state.reverse.ratings = {};
  return state.reverse;
}

function saveState() {
  const progress = getProgress();
  progress.index = currentIndex;
  progress.card = filtered[currentIndex]?.chinese || "";
  state.level = elements.level.value;
  localStorage.setItem(STATE_KEY, JSON.stringify(state));
}

function loadReports() {
  try {
    const saved = JSON.parse(localStorage.getItem(REPORTS_KEY));
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

function saveReports() {
  localStorage.setItem(REPORTS_KEY, JSON.stringify(reports));
}

function findReport(chinese, field) {
  return reports.find((report) => report.chinese === chinese && report.field === field);
}

// A sent report is finished once the published meaning differs from the reported one.
function dropResolvedReports() {
  const words = new Map(vocabulary.map((item) => [item.chinese, item]));
  const open = reports.filter((report) => (
    !report.sent || words.get(report.chinese)?.[report.field] === report.current
  ));
  if (open.length === reports.length) return;
  reports = open;
  saveReports();
}

function renderReportState() {
  const card = filtered[currentIndex];
  elements.reportButtons.forEach((button) => {
    const reported = Boolean(card && findReport(card.chinese, button.dataset.field));
    const label = button.dataset.field === "japanese_meaning" ? "意味" : "その他の意味";
    button.textContent = reported ? "報告済" : "報告";
    button.classList.toggle("is-reported", reported);
    button.setAttribute("aria-label", reported ? `「${label}」の報告を編集` : `「${label}」の誤りを報告`);
  });
  const unsent = reports.filter((report) => !report.sent).length;
  elements.sendReports.hidden = !unsent;
  elements.sendReports.textContent = `報告${unsent}件を送信`;
}

function openReport(field) {
  const card = filtered[currentIndex];
  const existing = findReport(card.chinese, field);
  stopSpeech();
  editedReport = { chinese: card.chinese, field, current: card[field] };
  elements.reportTitle.textContent =
    `「${card.chinese}」の${field === "japanese_meaning" ? "意味" : "その他の意味"}を報告`;
  elements.reportCorrection.value = existing?.correction || card[field];
  elements.reportNote.value = existing?.note || "";
  elements.reportDelete.hidden = !existing;
  elements.reportDialog.showModal();
}

function storeReport(report) {
  reports = reports.filter((item) => (
    item.chinese !== editedReport.chinese || item.field !== editedReport.field
  ));
  if (report) reports.push(report);
  saveReports();
  renderReportState();
}

function submitReport() {
  const correction = elements.reportCorrection.value.trim();
  storeReport({
    ...editedReport,
    // Unchanged text means that the user does not know the right meaning.
    correction: correction === editedReport.current ? "" : correction,
    note: elements.reportNote.value.trim(),
    sent: false,
  });
  announce("報告を保存しました");
}

function buildIssueUrl(items) {
  const payload = items.map(({ chinese, field, current, correction, note }) => (
    { chinese, field, current, correction, note }
  ));
  const body = `フラッシュカードアプリからの報告です。次回の収集時に反映されます。\n\n\`\`\`json\n${JSON.stringify(payload)}\n\`\`\`\n`;
  const title = `${REPORT_TITLE} ${items.length}件`;
  return `${REPORT_ISSUE_URL}?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`;
}

function sendReports() {
  openedReports = [];
  for (const report of reports.filter((item) => !item.sent)) {
    const next = [...openedReports, report];
    if (openedReports.length && buildIssueUrl(next).length > MAX_ISSUE_URL_LENGTH) break;
    openedReports = next;
  }
  if (!openedReports.length) return;
  window.open(buildIssueUrl(openedReports), "_blank", "noopener");
  // The app cannot see whether the issue was created, so ask before marking anything as sent.
  elements.sentDialog.showModal();
}

function confirmSent() {
  openedReports.forEach((report) => { report.sent = true; });
  saveReports();
  renderReportState();
  elements.sentDialog.close();
  const unsent = reports.filter((report) => !report.sent).length;
  announce(unsent ? `送信済みにしました（残り${unsent}件）` : "送信済みにしました");
}

function splitField(value) {
  return (value || "").split("|").map((item) => item.trim()).filter(Boolean);
}

function escapeHtml(value) {
  const span = document.createElement("span");
  span.textContent = value || "";
  return span.innerHTML;
}

function setOptionalText(block, target, value, prefix = "") {
  block.hidden = !value;
  target.textContent = value ? `${prefix}${value}` : "";
}

// Shrink the visible face's text until it fits, since cards have a fixed height and no scrollbar.
function fitCard() {
  const face = revealed ? elements.back : elements.cardFront;
  const fits = (scale) => {
    face.style.setProperty("--fit", scale);
    return face.scrollHeight <= face.clientHeight;
  };
  if (elements.card.hidden || fits(1)) return;
  let low = 0.2;
  let high = 1;
  for (let step = 0; step < 7; step += 1) {
    const middle = (low + high) / 2;
    if (fits(middle)) low = middle;
    else high = middle;
  }
  fits(low);
}

function getSketchScale() {
  const { clientWidth, clientHeight } = elements.sketchCanvas;
  if (!sketch.strokes.length) {
    sketch.width = clientWidth;
    sketch.height = clientHeight;
  }
  return Math.min(clientWidth / sketch.width, clientHeight / sketch.height);
}

function drawSketch() {
  const canvas = elements.sketchCanvas;
  elements.sketch.classList.toggle("is-empty", !sketch.strokes.length);
  elements.sketchUndo.disabled = !sketch.strokes.length;
  elements.sketchClear.disabled = !sketch.strokes.length;
  // The canvas has no size while the answer is shown.
  if (!canvas.clientWidth || !canvas.clientHeight) return;
  const ratio = window.devicePixelRatio || 1;
  const width = Math.round(canvas.clientWidth * ratio);
  const height = Math.round(canvas.clientHeight * ratio);
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;

  const context = canvas.getContext("2d");
  const scale = getSketchScale() * ratio;
  context.setTransform(1, 0, 0, 1, 0, 0);
  context.clearRect(0, 0, width, height);
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.lineWidth = 5;
  context.lineCap = "round";
  context.lineJoin = "round";
  context.strokeStyle = getComputedStyle(canvas).color;
  sketch.strokes.forEach(({ points }) => {
    context.beginPath();
    context.moveTo(points[0].x, points[0].y);
    // Starting with the first point again turns a single tap into a dot.
    points.forEach(({ x, y }) => context.lineTo(x, y));
    context.stroke();
  });
}

function getSketchPoint(event) {
  const bounds = elements.sketchCanvas.getBoundingClientRect();
  const scale = getSketchScale();
  return { x: (event.clientX - bounds.left) / scale, y: (event.clientY - bounds.top) / scale };
}

function startStroke(event) {
  if (activeStroke || event.button !== 0) return;
  // Close the on-screen keyboard and give the keyboard shortcuts back.
  elements.writingText.blur();
  elements.sketchCanvas.setPointerCapture(event.pointerId);
  activeStroke = { pointerId: event.pointerId, points: [getSketchPoint(event)] };
  sketch.strokes.push(activeStroke);
  drawSketch();
}

function extendStroke(event) {
  if (activeStroke?.pointerId !== event.pointerId) return;
  activeStroke.points.push(getSketchPoint(event));
  drawSketch();
}

function endStroke(event) {
  if (activeStroke?.pointerId === event.pointerId) activeStroke = null;
}

function undoStroke() {
  activeStroke = null;
  sketch.strokes.pop();
  drawSketch();
}

function clearSketch() {
  activeStroke = null;
  sketch.strokes = [];
  drawSketch();
}

// What was written stays while the same card is flipped, and is cleared for the next card.
function renderWriting(chinese) {
  elements.writing.hidden = !isReverse();
  elements.cardFront.classList.toggle("has-writing", isReverse());
  const card = `${isReverse()}:${chinese}`;
  if (card === writingCard) return;
  writingCard = card;
  elements.writingText.value = "";
  clearSketch();
}

function announce(message) {
  elements.status.textContent = message;
  elements.status.classList.add("visible");
  window.setTimeout(() => elements.status.classList.remove("visible"), 1600);
}

function stopSpeech() {
  if (!currentSpeech) return;
  currentSpeech.button.classList.remove("is-speaking");
  currentSpeech = null;
  window.speechSynthesis.cancel();
}

function findMandarinVoice(voices) {
  // Android reports "zh_CN" where other platforms report "zh-CN".
  const mandarin = voices.filter((voice) => /^(zh|cmn)([-_](Hans|CN)|$)/i.test(voice.lang));
  return mandarin.find((voice) => voice.localService) || mandarin[0];
}

function speak(text, button) {
  const wasSpeaking = currentSpeech?.button === button;
  stopSpeech();
  if (wasSpeaking) return;

  const voices = window.speechSynthesis.getVoices();
  const voice = findMandarinVoice(voices);
  // Another language's voice would teach a wrong pronunciation, so do not fall back to it.
  // An empty list only means that the browser has not loaded its voices yet.
  if (voices.length && !voice) {
    announce("中国語の音声がこの端末にありません");
    return;
  }

  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "zh-CN";
  utterance.rate = 0.85;
  if (voice) utterance.voice = voice;
  const speech = { utterance, button };
  const finish = () => {
    if (currentSpeech !== speech) return false;
    button.classList.remove("is-speaking");
    currentSpeech = null;
    return true;
  };
  utterance.onend = finish;
  utterance.onerror = () => {
    if (finish()) announce("音声を再生できませんでした");
  };
  currentSpeech = speech;
  button.classList.add("is-speaking");
  window.speechSynthesis.speak(utterance);
}

function createSpeakButton(text) {
  const button = elements.speakWord.cloneNode(true);
  button.removeAttribute("id");
  button.setAttribute("aria-label", `「${text}」を再生`);
  button.addEventListener("click", () => speak(text, button));
  return button;
}

function renderExamples(container, chineseValues, pinyinValues, japaneseValues) {
  const chinese = splitField(chineseValues);
  const pinyin = splitField(pinyinValues);
  const japanese = splitField(japaneseValues);
  container.replaceChildren();

  chinese.forEach((sentence, index) => {
    const item = document.createElement("div");
    item.className = "example";
    item.innerHTML = `
      <p class="example-chinese">${escapeHtml(sentence)}</p>
      ${pinyin[index] ? `<p class="example-pinyin">${escapeHtml(pinyin[index])}</p>` : ""}
      ${japanese[index] ? `<p class="example-japanese">${escapeHtml(japanese[index])}</p>` : ""}
    `;
    if (canSpeak) item.append(createSpeakButton(sentence));
    container.append(item);
  });
}

// Replace every occurrence of the word with an underline as wide as the word.
function appendWithBlanks(target, sentence, word) {
  sentence.split(word).forEach((part, index) => {
    if (index > 0) {
      const blank = document.createElement("span");
      blank.className = "blank";
      blank.style.setProperty("--characters", [...word].length);
      blank.setAttribute("role", "img");
      blank.setAttribute("aria-label", "空欄");
      target.append(blank);
    }
    target.append(part);
  });
}

function renderFrontExamples(container, item) {
  const japanese = splitField(item.example_japanese);
  container.replaceChildren();
  splitField(item.examples).forEach((sentence, index) => {
    const example = document.createElement("p");
    example.className = "front-example";
    container.append(example);
    if (!isReverse()) {
      example.textContent = sentence;
      return;
    }
    appendWithBlanks(example, sentence, item.chinese);
    if (!japanese[index]) return;
    const translation = document.createElement("p");
    translation.className = "front-example-japanese";
    translation.textContent = japanese[index];
    container.append(translation);
  });
}

function populateLevels() {
  const levels = [...new Set(vocabulary.map((item) => item.hsk_level).filter(Boolean))]
    .sort((a, b) => Number(a) - Number(b));
  levels.forEach((level) => {
    const option = document.createElement("option");
    option.value = level;
    option.textContent = `HSK ${level}`;
    elements.level.append(option);
  });
  if ([...elements.level.options].some((option) => option.value === state.level)) {
    elements.level.value = state.level;
  }
}

function getReviewState(chinese) {
  const review = getProgress().ratings[chinese];
  if (!review) return null;
  if (typeof review === "string") {
    return { knownCount: review === "known" ? 1 : 0, nextReviewAt: 0 };
  }
  if (typeof review.knownCount !== "number") return null;
  return review;
}

function scheduleNextReview(chinese) {
  const previous = getReviewState(chinese);
  const knownCount = Math.max(1, (previous?.knownCount || 0) + 1);
  const intervalDays = 3 * (2 ** (knownCount - 1));
  const nextReviewAt = Date.now() + intervalDays * 24 * 60 * 60 * 1000;
  getProgress().ratings[chinese] = { knownCount, nextReviewAt };
  return intervalDays;
}

function isKnown(chinese) {
  return getReviewState(chinese)?.knownCount > 0;
}

function sortByFrequency(items) {
  const rank = (item) => Number(item.frequency_rank) || Infinity;
  // Words without a rank go last. Subtracting two infinities would give NaN.
  return items.sort((a, b) => (rank(a) === rank(b) ? 0 : rank(a) - rank(b)));
}

// The deck holds every known word and the most frequent words that are not known yet, so it
// starts with 50 words and grows by one with each newly known word. Words marked known before
// the deck was limited stay in it, however rare they are.
function getDeck() {
  let unlearned = 0;
  return vocabulary.filter((item) => {
    if (isReverse() && !item.japanese_meaning) return false;
    if (isKnown(item.chinese)) return true;
    unlearned += 1;
    return unlearned <= UNLEARNED_WORDS;
  });
}

function filterCards(items) {
  const query = elements.search.value.trim().toLocaleLowerCase();
  const level = elements.level.value;
  const now = Date.now();
  return items.filter((item) => {
    if (level && item.hsk_level !== level) return false;
    const review = getReviewState(item.chinese);
    if (review && review.nextReviewAt > now) return false;
    if (!query) return true;
    const haystack = [
      item.chinese,
      item.pinyin,
      item.japanese_meaning,
      item.examples,
      item.example_pinyin,
      item.example_japanese,
      item.other_meanings,
      item.other_meaning_examples,
      item.other_meaning_example_pinyin,
      item.other_meaning_example_japanese,
    ].join(" ").toLocaleLowerCase();
    return haystack.includes(query);
  });
}

function applyFilters() {
  filtered = filterCards(getDeck());
  currentIndex = 0;
  revealed = false;
  saveState();
  render();
}

// applyFilters() overwrites the saved position, so read it first.
function applyFiltersAtSavedPosition() {
  const { card, index } = getProgress();
  applyFilters();
  const cardIndex = filtered.findIndex((item) => item.chinese === card);
  if (cardIndex >= 0) {
    currentIndex = cardIndex;
  } else if (Number.isInteger(index) && index >= 0) {
    currentIndex = Math.min(index, Math.max(0, filtered.length - 1));
  }
  render();
}

function toggleDirection() {
  saveState();
  state.direction = isReverse() ? "zh-ja" : "ja-zh";
  applyFiltersAtSavedPosition();
  announce(DIRECTIONS[state.direction].label);
}

function render() {
  stopSpeech();
  const direction = DIRECTIONS[isReverse() ? "ja-zh" : "zh-ja"];
  elements.direction.textContent = `${direction.short} ⇄`;
  elements.direction.setAttribute("aria-label", `出題方向を切り替え（現在: ${direction.label}）`);
  const hasCards = filtered.length > 0;
  elements.empty.hidden = hasCards;
  elements.card.hidden = !hasCards;
  elements.previous.disabled = !hasCards;
  elements.next.disabled = !hasCards;
  elements.reveal.disabled = !hasCards;
  elements.known.disabled = !hasCards || !revealed;
  const knownCount = vocabulary.filter((card) => isKnown(card.chinese)).length;
  elements.progress.textContent = `習得 ${knownCount}`;

  renderReportState();

  if (!hasCards) {
    elements.position.textContent = "0 / 0";
    elements.progressBar.style.width = "0%";
    return;
  }

  if (currentIndex >= filtered.length) currentIndex = 0;
  if (currentIndex < 0) currentIndex = filtered.length - 1;
  const item = filtered[currentIndex];

  elements.position.textContent = `${currentIndex + 1} / ${filtered.length}`;
  elements.progressBar.style.width = `${((currentIndex + 1) / filtered.length) * 100}%`;

  renderWriting(item.chinese);
  elements.chinese.hidden = isReverse();
  elements.chinese.textContent = isReverse() ? "" : item.chinese;
  setOptionalText(elements.frontMeaningBlock, elements.frontMeaning, isReverse() ? item.japanese_meaning : "");
  elements.backChinese.textContent = item.chinese;
  setOptionalText(elements.partOfSpeech, elements.partOfSpeech, item.part_of_speech, "品詞 ");
  setOptionalText(elements.cardLevel, elements.cardLevel, item.hsk_level, "HSK ");
  setOptionalText(elements.pinyinBlock, elements.pinyin, item.pinyin);
  // A word without pinyin can still be played.
  if (canSpeak) elements.pinyinBlock.hidden = false;
  elements.card.classList.toggle("is-revealed", revealed);
  elements.cardFront.hidden = revealed;
  const hasFrontExamples = Boolean(item.examples);
  elements.frontExamplesBlock.hidden = !hasFrontExamples;
  if (hasFrontExamples) renderFrontExamples(elements.frontExamples, item);
  elements.back.hidden = !revealed;
  elements.reveal.textContent = revealed ? "カードを隠す" : "答えを見る";
  setOptionalText(elements.meaningBlock, elements.meaning, item.japanese_meaning);
  setOptionalText(elements.otherMeaningBlock, elements.otherMeaning, item.other_meanings);

  const hasExamples = Boolean(item.examples);
  elements.examplesBlock.hidden = !hasExamples;
  if (hasExamples) renderExamples(elements.examples, item.examples, item.example_pinyin, item.example_japanese);

  const hasOtherExamples = Boolean(item.other_meaning_examples);
  elements.otherExamplesBlock.hidden = !hasOtherExamples;
  if (hasOtherExamples) {
    renderExamples(
      elements.otherExamples,
      item.other_meaning_examples,
      item.other_meaning_example_pinyin,
      item.other_meaning_example_japanese
    );
  }
  fitCard();
  saveState();
}

function reveal() {
  if (!filtered.length) return;
  revealed = !revealed;
  render();
}

function move(direction) {
  if (!filtered.length) return;
  currentIndex = (currentIndex + direction + filtered.length) % filtered.length;
  revealed = false;
  render();
}

function setRating(rating) {
  if (!filtered.length) return;
  const card = filtered[currentIndex];
  if (rating !== "known") return;
  const previousDeck = new Set(getDeck());
  const intervalDays = scheduleNextReview(card.chinese);
  // Without a new word, remove only this card so the study position and order are kept.
  filtered.splice(currentIndex, 1);
  const added = filterCards(getDeck().filter((item) => !previousDeck.has(item)));
  if (added.length) {
    filtered.push(...added);
    shuffleFiltered();
  }
  revealed = false;
  render();
  saveState();
  announce(`${card.chinese}: ${intervalDays}日後に再出題`);
}

function shuffleFiltered() {
  for (let index = filtered.length - 1; index > 0; index -= 1) {
    const swapIndex = Math.floor(Math.random() * (index + 1));
    [filtered[index], filtered[swapIndex]] = [filtered[swapIndex], filtered[index]];
  }
  currentIndex = 0;
}

function shuffleCards() {
  if (filtered.length < 2) return;
  shuffleFiltered();
  revealed = false;
  render();
  announce("カードをシャッフルしました");
}

function resetProgress() {
  const { label } = DIRECTIONS[isReverse() ? "ja-zh" : "zh-ja"];
  if (!window.confirm(`「${label}」の学習状態をすべてリセットしますか？`)) return;
  getProgress().ratings = {};
  saveState();
  applyFilters();
  announce("学習状態をリセットしました");
}

async function initialize() {
  try {
    if (!Array.isArray(window.CH_FLASHCARD_DATA)) {
      throw new Error("カードデータが読み込めません");
    }
    vocabulary = sortByFrequency(window.CH_FLASHCARD_DATA.filter((item) => item.chinese));
    dropResolvedReports();
    populateLevels();
    applyFiltersAtSavedPosition();
  } catch (error) {
    elements.empty.hidden = false;
    elements.card.hidden = true;
    elements.empty.querySelector("h2").textContent = "読み込みエラー";
    elements.empty.querySelector("p").textContent = error.message;
  }
}

elements.search.addEventListener("input", applyFilters);
elements.level.addEventListener("change", applyFilters);
elements.previous.addEventListener("click", () => move(-1));
elements.next.addEventListener("click", () => move(1));
elements.reveal.addEventListener("click", reveal);
// A drag that starts in the writing area can end outside it, so remember where it started.
elements.card.addEventListener("pointerdown", (event) => {
  pressedInWriting = Boolean(event.target.closest(".writing"));
});
elements.card.addEventListener("click", (event) => {
  if (!pressedInWriting && !event.target.closest("button, .writing")) reveal();
});
elements.sketchCanvas.addEventListener("pointerdown", startStroke);
elements.sketchCanvas.addEventListener("pointermove", extendStroke);
["pointerup", "pointercancel", "lostpointercapture"].forEach((type) => {
  elements.sketchCanvas.addEventListener(type, endStroke);
});
elements.sketchUndo.addEventListener("click", undoStroke);
elements.sketchClear.addEventListener("click", clearSketch);
new ResizeObserver(drawSketch).observe(elements.sketchCanvas);
elements.direction.addEventListener("click", toggleDirection);
elements.shuffle.addEventListener("click", shuffleCards);
elements.reset.addEventListener("click", resetProgress);
elements.known.addEventListener("click", () => setRating("known"));

elements.reportButtons.forEach((button) => {
  button.addEventListener("click", () => openReport(button.dataset.field));
});
elements.reportForm.addEventListener("submit", submitReport);
elements.reportCancel.addEventListener("click", () => elements.reportDialog.close());
elements.reportDelete.addEventListener("click", () => {
  storeReport(null);
  elements.reportDialog.close();
  announce("報告を取り消しました");
});
elements.sendReports.addEventListener("click", sendReports);
elements.sentYes.addEventListener("click", confirmSent);
elements.sentNo.addEventListener("click", () => elements.sentDialog.close());

elements.speakWord.hidden = !canSpeak;
elements.speakWord.addEventListener("click", () => {
  speak(filtered[currentIndex].chinese, elements.speakWord);
});
// Browsers load voices lazily; asking early makes them ready for the first tap.
if (canSpeak) window.speechSynthesis.getVoices();

window.addEventListener("resize", fitCard);
window.addEventListener("pagehide", stopSpeech);

document.addEventListener("keydown", (event) => {
  if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement) return;
  if (document.querySelector("dialog[open]")) return;
  // Let Space press these focused buttons instead of flipping the card.
  if (event.code === "Space" && event.target.closest?.(".speak-button, .report-button, .send-reports")) return;
  if (event.code === "Space") {
    event.preventDefault();
    reveal();
  } else if (event.key === "ArrowLeft") {
    move(-1);
  } else if (event.key === "ArrowRight") {
    move(1);
  } else if (event.key === "3" && revealed) {
    setRating("known");
  }
});

initialize();
