// Hisab Landing Page interactivity: clip-path language tabs, Listen Along sample walkthrough, trilingual glossary & privacy share card.
(() => {
  const $ = (id) => document.getElementById(id);

  const DEMO_COPY = {
    "od-IN": {
      name: "ଓଡ଼ିଆ (Odia)",
      steps: [
        ["demo-field-provider", "ଏହା Sunbeam Power Company ରୁ ଆପଣଙ୍କର ବିଦ୍ୟୁତ୍ ବିଲ୍ ଅଟେ।"],
        ["demo-field-amount", "ସମୁଦାୟ ଦେୟ ରାଶି ₹1,234 ଅଟେ।"],
        ["demo-field-due", "ଏହାକୁ 10 January 2027 ସୁଦ୍ଧା ପୈଠ କରନ୍ତୁ।"],
        ["demo-field-late", "ବିଳମ୍ବରେ ପୈଠ କଲେ ଅତିରିକ୍ତ ଶୁଳ୍କ ₹50 ଲାଗିବ।"],
        ["demo-field-extra", "ଏହି ଖର୍ଚ୍ଚକୁ ଭଲଭାବେ ଦେଖନ୍ତୁ: Previous arrears, ₹215।"],
      ],
      glossary: [
        [
          "ଫିକ୍ସଡ୍ ଚାର୍ଜ (ସ୍ଥାୟୀ ଶୁଳ୍କ)",
          "ସଂଯୋଗ ଚାଲୁ ରଖିବା ପାଇଁ ମାସିକ ନିର୍ଦ୍ଧାରିତ ଶୁଳ୍କ। ଗୋଟିଏ ବି ୟୁନିଟ୍ ବ୍ୟବହାର ନ କଲେ ମଧ୍ୟ ଏହା ଦେବାକୁ ପଡ଼େ।",
        ],
        [
          "ଏନର୍ଜି ଚାର୍ଜ (ବିଦ୍ୟୁତ୍ ବ୍ୟବହାର ଶୁଳ୍କ)",
          "ଏହି ବିଲିଂ ଅବଧିରେ ଆପଣ ବ୍ୟବହାର କରିଥିବା ବିଦ୍ୟୁତ୍ ୟୁନିଟ୍ (kWh) ପାଇଁ ଶୁଳ୍କ।",
        ],
        [
          "ଲେଟ୍ ଫି (ବିଳମ୍ବ ଶୁଳ୍କ)",
          "ଦେୟ ତାରିଖ ପରେ ବିଲ୍ ପୈଠ କଲେ ଲାଗୁଥିବା ଅତିରିକ୍ତ ଜରିମାନା।",
        ],
        [
          "ବିଲିଂ ଅବଧି",
          "ଯେଉଁ ମାସ ବା ତାରିଖ ମଧ୍ୟରେ ହୋଇଥିବା ବ୍ୟବହାରର ହିସାବ ଏହି ବିଲ୍‌ରେ ଅଛି।",
        ],
      ],
    },
    "hi-IN": {
      name: "हिन्दी (Hindi)",
      steps: [
        ["demo-field-provider", "यह Sunbeam Power Company से आपका बिजली बिल है।"],
        ["demo-field-amount", "कुल देय राशि ₹1,234 है।"],
        ["demo-field-due", "इसे 10 January 2027 तक जमा करें।"],
        ["demo-field-late", "देरी से भुगतान करने पर अतिरिक्त शुल्क ₹50 है।"],
        ["demo-field-extra", "इस शुल्क को ध्यान से देखें: Previous arrears, ₹215।"],
      ],
      glossary: [
        [
          "फिक्स्ड चार्ज (स्थायी शुल्क)",
          "कनेक्शन चालू रखने का मासिक तय शुल्क। बिजली कम या शून्य खर्च होने पर भी यह लगता है।",
        ],
        [
          "एनर्जी चार्ज (बिजली खपत शुल्क)",
          "इस बिलिंग अवधि में आपने जितनी यूनिट (kWh) बिजली इस्तेमाल की, उसका शुल्क।",
        ],
        [
          "लेट फ़ीस (विलंब शुल्क)",
          "अंतिम तारीख के बाद बिल जमा करने पर लगने वाला अतिरिक्त जुर्माना।",
        ],
        [
          "बिलिंग अवधि",
          "वह महीना या तारीख़ों की अवधि जिसके इस्तेमाल का हिसाब इस बिल में जुड़ा है।",
        ],
      ],
    },
    "en-IN": {
      name: "English",
      steps: [
        ["demo-field-provider", "This is your bill from Sunbeam Power Company."],
        ["demo-field-amount", "The total amount is 1,234 rupees."],
        ["demo-field-due", "Pay it by 10 January 2027."],
        ["demo-field-late", "If you pay late, the extra fee is 50 rupees."],
        ["demo-field-extra", "Look carefully at Previous arrears, 215 rupees."],
      ],
      glossary: [
        [
          "Fixed charge",
          "Monthly base fee for keeping your connection active, charged even if you use zero units.",
        ],
        [
          "Energy charge",
          "Cost of the electricity units (kWh) you actually used during this billing period.",
        ],
        [
          "Late fee",
          "Extra penalty added if the bill is paid after the printed due date.",
        ],
        [
          "Billing period",
          "The dates or month whose usage is counted in this bill.",
        ],
      ],
    },
  };

  let activeLang = "od-IN";
  let stepIndex = 0;

  function updateClipOverlay(btn) {
    const overlay = $("lang-tabs-overlay");
    const base = btn?.parentElement;
    if (!overlay || !base || !base.offsetWidth) return;
    const totalW = base.offsetWidth;
    const leftPct = (btn.offsetLeft / totalW) * 100;
    const rightPct = ((totalW - (btn.offsetLeft + btn.offsetWidth)) / totalW) * 100;
    overlay.style.clipPath = `inset(0 ${rightPct.toFixed(2)}% 0 ${leftPct.toFixed(2)}% round 9999px)`;
  }

  function crossfadeSwap(el, applyFn) {
    if (!el) return;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (reduced) {
      applyFn();
      return;
    }
    el.classList.add("is-transitioning");
    setTimeout(() => {
      applyFn();
      el.classList.remove("is-transitioning");
    }, 95);
  }

  function renderDemoStep(animateText = true) {
    const entry = DEMO_COPY[activeLang] || DEMO_COPY["od-IN"];
    const [targetId, sentence] = entry.steps[stepIndex];

    for (const [, [id]] of entry.steps.entries()) {
      $(id)?.classList.toggle("is-demo-highlight", id === targetId);
    }
    const countEl = $("demo-step-count");
    if (countEl) countEl.textContent = `Line ${stepIndex + 1} of ${entry.steps.length}`;

    const transcriptEl = $("demo-transcript");
    if (animateText) {
      crossfadeSwap(transcriptEl, () => {
        transcriptEl.textContent = `“${sentence}”`;
      });
    } else if (transcriptEl) {
      transcriptEl.textContent = `“${sentence}”`;
    }
  }

  function renderGlossaryPreview(animate = true) {
    const entry = DEMO_COPY[activeLang] || DEMO_COPY["od-IN"];
    const langLabel = $("glossary-lang-name");
    if (langLabel) langLabel.textContent = entry.name;

    const list = $("landing-glossary-list");
    if (!list) return;
    const populate = () => {
      list.textContent = "";
      for (const [term, desc] of entry.glossary) {
        const tile = document.createElement("div");
        tile.className = "glossary-tile";
        const dt = document.createElement("dt");
        dt.textContent = term;
        const dd = document.createElement("dd");
        dd.textContent = desc;
        tile.append(dt, dd);
        list.append(tile);
      }
    };
    if (animate) crossfadeSwap(list, populate);
    else populate();
  }

  function updateAppLinks() {
    const url = `/app?lang=${encodeURIComponent(activeLang)}`;
    document.querySelectorAll(".js-app-link").forEach((a) => {
      a.setAttribute("href", url);
    });
  }

  const tabButtons = [...document.querySelectorAll(".clip-tab[data-lang]")];
  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const lang = btn.dataset.lang;
      if (!DEMO_COPY[lang]) return;
      activeLang = lang;
      tabButtons.forEach((b) => {
        const selected = b === btn;
        b.classList.toggle("is-selected", selected);
        b.setAttribute("aria-pressed", String(selected));
      });
      updateClipOverlay(btn);
      updateAppLinks();
      renderDemoStep(true);
      renderGlossaryPreview(true);
    });
  });

  function advanceDemoStep() {
    const total = DEMO_COPY[activeLang].steps.length;
    stepIndex = (stepIndex + 1) % total;
    renderDemoStep(true);
  }

  $("demo-next-btn")?.addEventListener("click", advanceDemoStep);
  $("hero-step-btn")?.addEventListener("click", () => {
    advanceDemoStep();
    $("demo-transcript")?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  });

  // Initial state
  renderDemoStep(false);
  renderGlossaryPreview(false);
  updateAppLinks();
  requestAnimationFrame(() => {
    const selected = document.querySelector(".clip-tab.is-selected");
    if (selected) updateClipOverlay(selected);
  });
  window.addEventListener("resize", () => {
    const selected = document.querySelector(".clip-tab.is-selected");
    if (selected) updateClipOverlay(selected);
  });

  // Render genuine privacy-safe Bahi share card preview
  const shareCanvas = $("landing-share-canvas");
  if (shareCanvas && window.HisabShare) {
    const draw = () =>
      window.HisabShare.drawCard(shareCanvas, {
        amount: "₹1,234",
        due: "10 January 2027",
        units: "186 kWh",
      });
    draw();
    if (document.fonts?.ready) document.fonts.ready.then(draw).catch(() => {});
  }

  // Subtle IntersectionObserver reveals (skipped when reduced motion is preferred)
  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  if (!reducedMotion && typeof IntersectionObserver !== "undefined") {
    const sections = document.querySelectorAll(".reveal-section");
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            io.unobserve(entry.target);
          }
        }
      },
      { rootMargin: "0px 0px -60px 0px", threshold: 0.08 }
    );
    sections.forEach((sec) => {
      sec.classList.add("will-reveal");
      io.observe(sec);
    });
  }
})();
