const STATE_KEY = "ch-flashcard-state-v1";

const elements = {
  search: document.querySelector("#search-input-inline"),
  level: document.querySelector("#level-select-inline"),
  position: document.querySelector("#position-label"),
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
  frontExamplesBlock: document.querySelector("#front-examples-block"),
  frontExamples: document.querySelector("#front-examples"),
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
};

let vocabulary = [];
let filtered = [];
let currentIndex = 0;
let revealed = false;
let state = loadState();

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

function saveState() {
  state.index = currentIndex;
  state.card = filtered[currentIndex]?.chinese || "";
  state.level = elements.level.value;
  localStorage.setItem(STATE_KEY, JSON.stringify(state));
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

function announce(message) {
  elements.status.textContent = message;
  elements.status.classList.add("visible");
  window.setTimeout(() => elements.status.classList.remove("visible"), 1600);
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
    container.append(item);
  });
}

function renderFrontExamples(container, chineseValues) {
  container.replaceChildren();
  splitField(chineseValues).forEach((sentence) => {
    const item = document.createElement("p");
    item.className = "front-example";
    item.textContent = sentence;
    container.append(item);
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
  const review = state.ratings[chinese];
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
  state.ratings[chinese] = { knownCount, nextReviewAt };
  return intervalDays;
}

function applyFilters() {
  const query = elements.search.value.trim().toLocaleLowerCase();
  const level = elements.level.value;
  const now = Date.now();
  filtered = vocabulary.filter((item) => {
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
  currentIndex = 0;
  revealed = false;
  saveState();
  render();
}

function render() {
  const hasCards = filtered.length > 0;
  elements.empty.hidden = hasCards;
  elements.card.hidden = !hasCards;
  elements.previous.disabled = !hasCards;
  elements.next.disabled = !hasCards;
  elements.reveal.disabled = !hasCards;
  elements.known.disabled = !hasCards || !revealed;
  const knownCount = vocabulary.filter((card) => getReviewState(card.chinese)?.knownCount > 0).length;
  elements.progress.textContent = `習得 ${knownCount}`;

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

  elements.chinese.textContent = item.chinese;
  elements.backChinese.textContent = item.chinese;
  setOptionalText(elements.partOfSpeech, elements.partOfSpeech, item.part_of_speech, "品詞 ");
  setOptionalText(elements.cardLevel, elements.cardLevel, item.hsk_level, "HSK ");
  setOptionalText(elements.pinyinBlock, elements.pinyin, item.pinyin);
  elements.card.classList.toggle("is-revealed", revealed);
  elements.cardFront.hidden = revealed;
  const hasFrontExamples = Boolean(item.examples);
  elements.frontExamplesBlock.hidden = !hasFrontExamples;
  if (hasFrontExamples) renderFrontExamples(elements.frontExamples, item.examples);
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
  const intervalDays = scheduleNextReview(card.chinese);
  // Remove only this card so the study position and shuffled order are kept.
  filtered.splice(currentIndex, 1);
  revealed = false;
  render();
  saveState();
  announce(`${card.chinese}: ${intervalDays}日後に再出題`);
}

function shuffleCards() {
  if (filtered.length < 2) return;
  for (let index = filtered.length - 1; index > 0; index -= 1) {
    const swapIndex = Math.floor(Math.random() * (index + 1));
    [filtered[index], filtered[swapIndex]] = [filtered[swapIndex], filtered[index]];
  }
  currentIndex = 0;
  revealed = false;
  render();
  announce("カードをシャッフルしました");
}

function resetProgress() {
  if (!window.confirm("すべての学習状態をリセットしますか？")) return;
  state.ratings = {};
  saveState();
  applyFilters();
  announce("学習状態をリセットしました");
}

async function initialize() {
  try {
    if (!Array.isArray(window.CH_FLASHCARD_DATA)) {
      throw new Error("カードデータが読み込めません");
    }
    vocabulary = window.CH_FLASHCARD_DATA.filter((item) => item.chinese);
    // applyFilters() overwrites the saved position, so read it first.
    const { card: savedCard, index: savedIndex } = state;
    populateLevels();
    applyFilters();
    const cardIndex = filtered.findIndex((item) => item.chinese === savedCard);
    if (cardIndex >= 0) {
      currentIndex = cardIndex;
    } else if (Number.isInteger(savedIndex) && savedIndex >= 0) {
      currentIndex = Math.min(savedIndex, Math.max(0, filtered.length - 1));
    }
    render();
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
elements.card.addEventListener("click", (event) => {
  if (!event.target.closest("button")) reveal();
});
elements.shuffle.addEventListener("click", shuffleCards);
elements.reset.addEventListener("click", resetProgress);
elements.known.addEventListener("click", () => setRating("known"));

window.addEventListener("resize", fitCard);

document.addEventListener("keydown", (event) => {
  if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement) return;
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
