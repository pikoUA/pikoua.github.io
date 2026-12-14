// Відправка повідомлень у Google Форму PIKO (анонімні питання та звернення).
// Заповни ID форми та номери полів (entry.XXXX) — і все запрацює.
const PIKO_FORM = {
  id: "",            // те, що між /forms/d/e/ і /viewform у посиланні на форму
  fields: {
    type: "",        // entry.… для питання «Тип»
    text: "",        // entry.… для питання «Повідомлення»
    contact: "",     // entry.… для питання «Контакти»
  },
};
const PIKO_FORM_READY = !!(PIKO_FORM.id && PIKO_FORM.fields.type && PIKO_FORM.fields.text && PIKO_FORM.fields.contact);

async function pikoSend({ type, text, contact }) {
  if (!PIKO_FORM_READY) throw new Error("form not configured");
  const body = new URLSearchParams();
  body.append(PIKO_FORM.fields.type, type);
  body.append(PIKO_FORM.fields.text, text);
  body.append(PIKO_FORM.fields.contact, contact || "—");
  // Google не дозволяє читати відповідь (no-cors), але повідомлення доходить
  await fetch(`https://docs.google.com/forms/d/e/${PIKO_FORM.id}/formResponse`, { method: "POST", mode: "no-cors", body });
}

// Простий захист від спаму: не частіше ніж раз на хвилину з одного пристрою
function pikoCooldownLeft(key) {
  const last = +localStorage.getItem(key) || 0;
  return Math.max(0, Math.ceil((last + 60000 - Date.now()) / 1000));
}
function pikoMarkSent(key) { localStorage.setItem(key, Date.now()); }
