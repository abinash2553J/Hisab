// Share card and calendar reminder. Uses only amount, due date and units.
window.HisabShare = (() => {
  const FONT = '"Anek Latin", "Anek Odia", "Anek Devanagari", system-ui, sans-serif';
  const pad = (n) => String(n).padStart(2, "0");

  function drawCard(canvas, { amount, due, units }) {
    canvas.width = 1200;
    canvas.height = 675;
    const ctx = canvas.getContext("2d");

    ctx.fillStyle = "#F6F1E7";
    ctx.fillRect(0, 0, 1200, 675);
    ctx.fillStyle = "#FFFDF9";
    ctx.fillRect(60, 60, 1080, 555);
    ctx.fillStyle = "#EFE8D8";
    ctx.fillRect(60, 360, 1080, 255);

    ctx.strokeStyle = "#CFC5B2";
    ctx.lineWidth = 3;
    ctx.strokeRect(60, 60, 1080, 555);
    ctx.setLineDash([16, 12]);
    ctx.beginPath();
    ctx.moveTo(60, 360);
    ctx.lineTo(1140, 360);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "#575E66";
    ctx.font = `600 34px ${FONT}`;
    ctx.fillText("AMOUNT DUE", 110, 150);
    ctx.fillStyle = "#1F2328";
    ctx.font = `700 130px ${FONT}`;
    ctx.fillText(amount, 110, 290, 980);

    ctx.fillStyle = "#575E66";
    ctx.font = `400 32px ${FONT}`;
    ctx.fillText("Due date", 110, 430);
    ctx.fillStyle = "#1F2328";
    ctx.font = `700 56px ${FONT}`;
    ctx.fillText(due, 110, 500, units ? 560 : 980);

    if (units) {
      ctx.fillStyle = "#575E66";
      ctx.font = `400 32px ${FONT}`;
      ctx.fillText("Units", 760, 430);
      ctx.fillStyle = "#1F2328";
      ctx.font = `700 56px ${FONT}`;
      ctx.fillText(units, 760, 500, 330);
    }

    ctx.fillStyle = "#A84612";
    ctx.font = `600 30px ${FONT}`;
    ctx.fillText("Hisab", 110, 575);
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
