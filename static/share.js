// Share card and calendar reminder. Uses only amount, due date and units.
window.HisabShare = (() => {
  const SERIF = '"Newsreader", "Anek Odia", "Anek Devanagari", Georgia, serif';
  const SANS = '"Anek Latin", "Anek Odia", "Anek Devanagari", system-ui, sans-serif';
  const pad = (n) => String(n).padStart(2, "0");

  function drawCard(canvas, { amount, due, units }) {
    canvas.width = 1200;
    canvas.height = 675;
    const ctx = canvas.getContext("2d");

    // Khadi cream canvas + elevated white Bahi slip + warm lower band
    ctx.fillStyle = "#f7f1e8";
    ctx.fillRect(0, 0, 1200, 675);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(60, 60, 1080, 555);
    ctx.fillStyle = "#efe7da";
    ctx.fillRect(60, 365, 1080, 250);

    // Bahi-khata double stitched top ledger rule in Geru clay
    ctx.fillStyle = "#6b443d";
    ctx.fillRect(60, 60, 1080, 6);
    ctx.fillRect(60, 70, 1080, 1.5);

    ctx.strokeStyle = "#e1dcd3";
    ctx.lineWidth = 2;
    ctx.strokeRect(60, 60, 1080, 555);
    ctx.strokeStyle = "#cccac7";
    ctx.setLineDash([14, 10]);
    ctx.beginPath();
    ctx.moveTo(80, 365);
    ctx.lineTo(1120, 365);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "#4a4741";
    ctx.font = `700 26px ${SANS}`;
    ctx.fillText("AMOUNT DUE", 110, 148);
    ctx.fillStyle = "#1c1b1a";
    ctx.font = `400 134px ${SERIF}`;
    ctx.fillText(amount, 110, 292, 980);

    ctx.fillStyle = "#4a4741";
    ctx.font = `600 28px ${SANS}`;
    ctx.fillText("Due date", 110, 430);
    ctx.fillStyle = "#1c1b1a";
    ctx.font = `400 54px ${SERIF}`;
    ctx.fillText(due, 110, 498, units ? 560 : 980);

    if (units) {
      ctx.fillStyle = "#4a4741";
      ctx.font = `600 28px ${SANS}`;
      ctx.fillText("Units", 760, 430);
      ctx.fillStyle = "#1c1b1a";
      ctx.font = `600 50px ${SANS}`;
      ctx.fillText(units, 760, 498, 330);
    }

    ctx.fillStyle = "#a6341b";
    ctx.font = `500 30px ${SERIF}`;
    ctx.fillText("Hisab", 110, 578);
  }

  // Same India-time "today" the server uses for days_left.
  function dueDate(daysLeft) {
    const ist = new Date(Date.now() + 330 * 60000);
    return new Date(Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + daysLeft));
  }

  const ymd = (d) => `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}`;
  const esc = (s) => String(s).replace(/[\\;,]/g, "\\$&").replace(/\n/g, "\\n");

  function icsFor(date, amountText) {
    const next = new Date(date.getTime() + 86400000);
    const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
    const uid = `${globalThis.crypto?.randomUUID?.() ?? Date.now()}@hisab`;
    const summary = amountText ? `Bill due: ${amountText}` : "Bill due";
    return [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//Hisab//Bill reminder//EN",
      "BEGIN:VEVENT",
      `UID:${uid}`,
      `DTSTAMP:${stamp}`,
      `DTSTART;VALUE=DATE:${ymd(date)}`,
      `DTEND;VALUE=DATE:${ymd(next)}`,
      `SUMMARY:${esc(summary)}`,
      "BEGIN:VALARM",
      "ACTION:DISPLAY",
      "DESCRIPTION:Bill due tomorrow",
      "TRIGGER:-P1D",
      "END:VALARM",
      "END:VEVENT",
      "END:VCALENDAR",
      "",
    ].join("\r\n");
  }

  return { drawCard, dueDate, icsFor, ymd };
})();
