(() => {
  const note = document.getElementById("note");
  const project = document.getElementById("project");
  const form = document.getElementById("form");
  const submit = document.getElementById("submit");
  const sampleBtn = document.getElementById("sample");
  const cancelBtn = document.getElementById("cancel");
  const statusEl = document.getElementById("status");
  const empty = document.getElementById("empty");
  const result = document.getElementById("result");
  const noteError = document.getElementById("note-error");
  const projectError = document.getElementById("project-error");
  const docFile = document.getElementById("doc-file");
  const docError = document.getElementById("doc-error");

  let limits = { min_chars: 30, max_chars: 8000, sample_text: "", sample_project: "" };
  let current = null;
  let abortCtl = null;
  let sending = false;

  function showStatus(text, isError) {
    statusEl.hidden = !text;
    statusEl.textContent = text || "";
    statusEl.className = "banner" + (isError ? " error" : "");
  }

  function uuid() {
    return crypto.randomUUID();
  }

  function clientValidate() {
    noteError.textContent = "";
    projectError.textContent = "";
    const text = note.value.trim();
    if (text.length < limits.min_chars) {
      noteError.textContent = `Потрібно щонайменше ${limits.min_chars} символів (зараз ${text.length}).`;
      return false;
    }
    if (text.length > limits.max_chars) {
      noteError.textContent = `Максимум ${limits.max_chars} символів.`;
      return false;
    }
    return true;
  }

  function originLabel(o) {
    const map = {
      main: "основна модель",
      fallback: "запасний шлях",
      cache: "кеш",
      mock: "навчальний mock",
      recorded: "записана відповідь",
    };
    return map[o] || o;
  }

  function renderResult(data) {
    current = data;
    empty.hidden = true;
    result.hidden = false;
    document.getElementById("result-title").textContent = data.title;
    const origin = document.getElementById("origin-line");
    origin.textContent = "";
    const b1 = document.createElement("span");
    b1.className = "badge";
    b1.textContent = "походження: " + originLabel(data.origin);
    const b2 = document.createElement("span");
    b2.className = "badge";
    b2.textContent = data.cached ? "cached" : "live";
    const b3 = document.createElement("span");
    b3.className = "badge";
    b3.textContent = "версія " + data.version;
    origin.append(b1, b2, b3);

    const insuff = document.getElementById("insufficient");
    insuff.hidden = !data.insufficient_data;

    const tasks = document.getElementById("tasks");
    tasks.textContent = "";
    (data.tasks || []).forEach((t) => {
      const div = document.createElement("div");
      div.className = "task";
      const h = document.createElement("strong");
      h.textContent = t.title;
      const p = document.createElement("p");
      p.textContent = t.details || "";
      const m = document.createElement("p");
      m.className = "meta";
      m.textContent = `${t.id} · ${t.priority} · дедлайн: ${t.deadline || "немає"} · залежить від: ${(t.depends_on || []).join(", ") || "—"}`;
      div.append(h, p, m);
      tasks.append(div);
    });

    const fillList = (id, items) => {
      const ul = document.getElementById(id);
      ul.textContent = "";
      (items || []).forEach((q) => {
        const li = document.createElement("li");
        li.textContent = q;
        ul.append(li);
      });
      if (!items || !items.length) {
        const li = document.createElement("li");
        li.textContent = "немає";
        ul.append(li);
      }
    };
    fillList("assumptions", data.assumptions);
    fillList("questions", data.clarifying_questions);
    document.getElementById("edit-json").value = JSON.stringify(
      {
        title: data.title,
        tasks: data.tasks,
        assumptions: data.assumptions,
        insufficient_data: data.insufficient_data,
        clarifying_questions: data.clarifying_questions,
      },
      null,
      2
    );
  }

  async function loadExample() {
    const res = await fetch("/api/example");
    limits = await res.json();
    document.getElementById("min-chars").textContent = String(limits.min_chars);
    document.getElementById("max-chars").textContent = String(limits.max_chars);
    note.maxLength = limits.max_chars;
  }

  sampleBtn.addEventListener("click", () => {
    note.value = limits.sample_text;
    project.value = limits.sample_project;
    noteError.textContent = "";
    if (docError) docError.textContent = "";
    showStatus("Підставлено приклад. Можна генерувати.", false);
  });

  if (docFile) {
    docFile.addEventListener("change", async () => {
      if (docError) docError.textContent = "";
      const f = docFile.files && docFile.files[0];
      if (!f) return;
      showStatus("Читаю документ…", false);
      const fd = new FormData();
      fd.append("file", f, f.name);
      try {
        const res = await fetch("/api/documents/extract", { method: "POST", body: fd });
        const data = await res.json();
        if (!res.ok) {
          if (docError) docError.textContent = data.message || "Не вдалося прочитати файл";
          showStatus(data.message || "Помилка файлу", true);
          docFile.value = "";
          return;
        }
        note.value = data.text;
        noteError.textContent = "";
        let msg = `Вставлено текст з «${data.filename}» (${data.chars} символів).`;
        if (data.truncated) msg += " Текст обрізано до ліміту 8000 символів.";
        msg += " За потреби допишіть і натисніть «Згенерувати».";
        showStatus(msg, false);
      } catch {
        if (docError) docError.textContent = "Мережева помилка під час читання файлу.";
        showStatus("Мережева помилка під час читання файлу.", true);
      } finally {
        docFile.value = "";
      }
    });
  }

  cancelBtn.addEventListener("click", () => {
    if (abortCtl) abortCtl.abort();
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (sending) return;
    if (!clientValidate()) {
      showStatus("Виправте поля форми — текст збережено.", true);
      return;
    }
    sending = true;
    submit.disabled = true;
    cancelBtn.hidden = false;
    abortCtl = new AbortController();
    showStatus("Етапи: перевірка входу → виклик моделі → валідація…", false);
    try {
      const res = await fetch("/api/checklists", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": uuid(),
          "X-Request-ID": uuid(),
        },
        body: JSON.stringify({
          text: note.value,
          project_name: project.value || null,
          owner_id: "local-user",
        }),
        signal: abortCtl.signal,
      });
      const data = await res.json();
      if (!res.ok) {
        showStatus(data.message || "Помилка", true);
        if (data.kind === "validation" || data.kind === "insufficient_input") {
          noteError.textContent = data.message;
        }
        return;
      }
      showStatus("Готово. Етапи: " + (data.progress || []).join(" → "), false);
      renderResult(data);
      loadVersions(data.id);
    } catch (err) {
      if (err.name === "AbortError") {
        showStatus("Запит скасовано. Текст нотатки збережено.", false);
      } else {
        showStatus("Мережева помилка. Текст нотатки збережено.", true);
      }
    } finally {
      sending = false;
      submit.disabled = false;
      cancelBtn.hidden = true;
    }
  });

  async function loadVersions(id) {
    const res = await fetch(`/api/checklists/${id}/versions`);
    if (!res.ok) return;
    const data = await res.json();
    const el = document.getElementById("versions");
    el.textContent = "Збережені версії: " + data.versions.map((v) => "v" + v.version).join(", ");
  }

  document.getElementById("edit-toggle").addEventListener("click", () => {
    const f = document.getElementById("edit-form");
    f.hidden = !f.hidden;
  });

  document.getElementById("edit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = document.getElementById("edit-error");
    err.textContent = "";
    let body;
    try {
      body = JSON.parse(document.getElementById("edit-json").value);
    } catch {
      err.textContent = "JSON некоректний — виправте перед збереженням.";
      return;
    }
    const res = await fetch(`/api/checklists/${current.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      err.textContent = data.message || "Не вдалося зберегти";
      return;
    }
    renderResult(data);
    loadVersions(data.id);
    showStatus("Збережено нову версію " + data.version, false);
  });

  document.getElementById("retry").addEventListener("click", async () => {
    if (!current || sending) return;
    sending = true;
    document.getElementById("retry").disabled = true;
    showStatus("Новий варіант, кеш обійдено…", false);
    try {
      const res = await fetch(`/api/checklists/${current.id}/retry`, {
        method: "POST",
        headers: { "Idempotency-Key": uuid() },
      });
      const data = await res.json();
      if (!res.ok) {
        showStatus(data.message, true);
        return;
      }
      renderResult(data);
      showStatus("Згенеровано новий варіант.", false);
    } finally {
      sending = false;
      document.getElementById("retry").disabled = false;
    }
  });

  loadExample().catch(() => showStatus("Не вдалося завантажити приклад.", true));
})();