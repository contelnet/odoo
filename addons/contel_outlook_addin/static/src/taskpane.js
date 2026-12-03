(function () {
    "use strict";

    const TOKEN_KEY = "contel_outlook_api_token_v1";
    const MODE_KEY = "contel_outlook_ticket_mode_v1";

    const appEl = document.getElementById("app");
    const BASE_URL = (appEl && appEl.dataset.baseUrl) || window.location.origin;

    const state = {
        token: localStorage.getItem(TOKEN_KEY) || "",
        mode: localStorage.getItem(MODE_KEY) || "company",
        searchOpen: false,
        searchTerm: "",
        loggedTicketIds: new Set(),
        mail: {
            email: "",
            name: "",
            subject: "",
            body_html: "",
        },
        context: null,
    };

    const $ = (id) => document.getElementById(id);

    function showToast(msg, type = "ok") {
        const box = $("toast-box");
        if (!box) return;
        box.textContent = msg;
        box.className = `co-toast ${type === "err" ? "co-toast--err" : "co-toast--ok"}`;
        clearTimeout(showToast._t);
        showToast._t = setTimeout(() => box.classList.add("co-hidden"), 3500);
    }

    function showScreen(name) {
        $("view-login").classList.toggle("co-hidden", name !== "login");
        $("view-main").classList.toggle("co-hidden", name !== "main");
    }

    async function apiFetch(path, payload) {
        const headers = { "Content-Type": "application/json" };
        if (state.token) {
            headers["Authorization"] = `Bearer ${state.token}`;
        }
        const resp = await fetch(`${BASE_URL}${path}`, {
            method: "POST",
            headers,
            body: JSON.stringify(payload || {}),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.status === 401) {
            state.token = "";
            localStorage.removeItem(TOKEN_KEY);
            showScreen("login");
            throw new Error("unauthorized");
        }
        if (!resp.ok || data.error) {
            throw new Error(data.error || `HTTP ${resp.status}`);
        }
        return data;
    }

    function readCurrentOutlookMail() {
        return new Promise((resolve) => {
            try {
                const mailbox = window.Office && Office.context && Office.context.mailbox;
                const item = mailbox && mailbox.item;
                if (!item) {
                    resolve({
                        email: "",
                        name: "Vista previa navegador",
                        subject: "Correo de prueba",
                        body_html: "<p>Abre este panel desde Outlook para leer el correo actual.</p>",
                    });
                    return;
                }
                const from = item.from || {};
                const mail = {
                    email: from.emailAddress || "",
                    name: from.displayName || from.emailAddress || "",
                    subject: item.subject || "",
                    body_html: "",
                };
                if (item.body && typeof item.body.getAsync === "function") {
                    item.body.getAsync(Office.CoercionType.Html, (res) => {
                        if (res && res.status === Office.AsyncResultStatus.Succeeded) {
                            mail.body_html = res.value || "";
                        }
                        resolve(mail);
                    });
                } else {
                    resolve(mail);
                }
            } catch (err) {
                console.warn("Office.js read error:", err);
                resolve({ email: "", name: "", subject: "", body_html: "" });
            }
        });
    }

    function getInitials(name) {
        const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
        if (!parts.length) return "?";
        if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
        return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }

    function renderTicketList(containerEl, tickets, emptyText) {
        containerEl.innerHTML = "";
        if (!tickets || !tickets.length) {
            const empty = document.createElement("div");
            empty.className = "co-empty";
            empty.textContent = emptyText;
            containerEl.appendChild(empty);
            return;
        }
        for (const t of tickets) {
            const row = document.createElement("div");
            row.className = "co-ticket-item";

            const main = document.createElement("div");
            main.className = "co-ticket-main";
            main.title = "Abrir caso en Odoo";
            main.addEventListener("click", () => {
                if (t.url) window.open(t.url, "_blank", "noopener");
            });

            const title = document.createElement("div");
            title.className = "co-ticket-title";
            if (t.number) {
                const code = document.createElement("span");
                code.className = "co-ticket-code";
                code.textContent = `[${t.number}]`;
                title.appendChild(code);
            }
            title.appendChild(document.createTextNode(t.name || "Sin título"));

            const meta = document.createElement("div");
            meta.className = "co-ticket-meta";
            const metaParts = [t.customer_name, t.stage_name].filter(Boolean);
            meta.textContent = metaParts.join(" · ") || "Sin cliente";

            main.appendChild(title);
            main.appendChild(meta);

            const btn = document.createElement("button");
            btn.type = "button";
            const isDone = state.loggedTicketIds.has(t.id);
            btn.className = `co-mail-btn ${isDone ? "is-done" : ""}`;
            btn.title = isDone ? "Correo añadido a este caso" : "Añadir este correo al caso";
            btn.innerHTML = isDone
                ? "✓"
                : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg>';
            btn.addEventListener("click", async (ev) => {
                ev.stopPropagation();
                await appendToTicket(t, btn);
            });

            row.appendChild(main);
            row.appendChild(btn);
            containerEl.appendChild(row);
        }
    }

    function renderContext() {
        const ctx = state.context;
        if (!ctx) return;

        $("contact-avatar").textContent = getInitials(ctx.partner?.name || state.mail.name);
        $("contact-name").textContent = ctx.partner?.name || state.mail.name || "Sin remitente";
        $("contact-email").textContent = ctx.partner?.email || state.mail.email || "";

        const pill = $("contact-company-pill");
        if (ctx.company && ctx.company.name) {
            pill.textContent = ctx.company.name;
            pill.classList.remove("co-hidden");
        } else {
            pill.classList.add("co-hidden");
        }

        const companyTickets = ctx.company_tickets || [];
        const recentTickets = ctx.recent_tickets || [];
        $("count-company").textContent = companyTickets.length;
        $("count-recent").textContent = recentTickets.length;

        $("tab-company").classList.toggle("is-active", state.mode === "company");
        $("tab-recent").classList.toggle("is-active", state.mode === "recent");

        const activeTickets = state.mode === "company" ? companyTickets : recentTickets;
        $("tickets-count").textContent = `(${activeTickets.length})`;
        renderTicketList(
            $("tickets-list"),
            activeTickets,
            state.mode === "company"
                ? "Esta empresa no tiene tickets abiertos. Cambia a «Recientes» o usa la lupa."
                : "No hay tickets recientes."
        );

        const compCard = $("company-card");
        if (ctx.company) {
            $("company-name").textContent = ctx.company.name || "";
            $("company-address").textContent = ctx.company.address ? `📍 ${ctx.company.address}` : "";
            $("company-phone").textContent = ctx.company.phone ? `📞 ${ctx.company.phone}` : "";
            $("company-email").textContent = ctx.company.email ? `✉ ${ctx.company.email}` : "";
            compCard.classList.remove("co-hidden");
        } else {
            compCard.classList.add("co-hidden");
        }

        $("logged-user").textContent = ctx.user_name || "";
    }

    async function loadContext(keepSearch = false) {
        if (!state.token) {
            showScreen("login");
            return;
        }
        showScreen("main");
        $("tickets-loading").classList.remove("co-hidden");
        try {
            state.mail = await readCurrentOutlookMail();
            const ctx = await apiFetch("/contel_outlook/api/context", {
                email: state.mail.email,
                name: state.mail.name,
                mode: state.mode,
                search_term: keepSearch ? state.searchTerm : "",
            });
            state.context = ctx;
            renderContext();
            if (keepSearch && state.searchTerm) {
                renderTicketList(
                    $("search-results"),
                    ctx.search_tickets || [],
                    "No se encontraron casos con esa búsqueda."
                );
            }
        } catch (err) {
            if (err.message !== "unauthorized") {
                showToast(`Error al cargar datos: ${err.message}`, "err");
            }
        } finally {
            $("tickets-loading").classList.add("co-hidden");
        }
    }

    async function runSearch(term) {
        state.searchTerm = (term || "").trim();
        if (!state.searchTerm) {
            $("search-results").innerHTML = "";
            return;
        }
        try {
            const ctx = await apiFetch("/contel_outlook/api/context", {
                email: state.mail.email,
                name: state.mail.name,
                mode: state.mode,
                search_term: state.searchTerm,
            });
            renderTicketList(
                $("search-results"),
                ctx.search_tickets || [],
                "No se encontraron casos con esa búsqueda."
            );
        } catch (err) {
            if (err.message !== "unauthorized") {
                showToast(`Error buscando casos: ${err.message}`, "err");
            }
        }
    }

    async function createTicket() {
        const btn = $("btn-create-ticket");
        btn.disabled = true;
        try {
            state.mail = await readCurrentOutlookMail();
            const res = await apiFetch("/contel_outlook/api/ticket/create", state.mail);
            const t = res.ticket;
            if (t) {
                state.loggedTicketIds.add(t.id);
                showToast(`Caso ${t.number || t.name} creado correctamente.`);
                await loadContext(state.searchOpen);
            }
        } catch (err) {
            if (err.message !== "unauthorized") {
                showToast(`No se pudo crear el caso: ${err.message}`, "err");
            }
        } finally {
            btn.disabled = false;
        }
    }

    async function appendToTicket(ticket, btnEl) {
        btnEl.disabled = true;
        try {
            state.mail = await readCurrentOutlookMail();
            await apiFetch("/contel_outlook/api/ticket/append", {
                ticket_id: ticket.id,
                ...state.mail,
            });
            state.loggedTicketIds.add(ticket.id);
            btnEl.classList.add("is-done");
            btnEl.innerHTML = "✓";
            showToast(`Correo añadido a ${ticket.number || ticket.name}.`);
        } catch (err) {
            if (err.message !== "unauthorized") {
                showToast(`Error al añadir correo: ${err.message}`, "err");
            }
        } finally {
            btnEl.disabled = false;
        }
    }

    function startSsoLogin() {
        const authUrl = `${BASE_URL}/contel_outlook/auth_start`;
        const errBox = $("login-error");
        errBox.classList.add("co-hidden");

        // Inside Outlook: use Office Dialog API so Microsoft 365 OAuth works without popup blockers
        if (window.Office && Office.context && Office.context.ui && typeof Office.context.ui.displayDialogAsync === "function") {
            Office.context.ui.displayDialogAsync(
                authUrl,
                { height: 65, width: 45, promptBeforeOpen: false },
                (asyncResult) => {
                    if (asyncResult.status !== Office.AsyncResultStatus.Succeeded) {
                        const code = asyncResult.error ? asyncResult.error.code : "";
                        const msg = asyncResult.error ? asyncResult.error.message : "";
                        errBox.textContent = `No se pudo abrir la ventana de login (${code} ${msg}). Puedes entrar con contraseña abajo.`;
                        errBox.classList.remove("co-hidden");
                        return;
                    }
                    const dialog = asyncResult.value;
                    dialog.addEventHandler(Office.EventType.DialogMessageReceived, async (arg) => {
                        try {
                            const parsed = JSON.parse(arg.message || "{}");
                            if (parsed.token) {
                                state.token = parsed.token;
                                localStorage.setItem(TOKEN_KEY, parsed.token);
                                dialog.close();
                                await loadContext(false);
                            }
                        } catch (e) {
                            console.error("Dialog parse error", e);
                        }
                    });
                }
            );
            return;
        }

        // Browser preview fallback
        const onMsg = async (ev) => {
            if (ev.origin !== window.location.origin) return;
            if (ev.data && ev.data.type === "contel_outlook_auth" && ev.data.token) {
                window.removeEventListener("message", onMsg);
                state.token = ev.data.token;
                localStorage.setItem(TOKEN_KEY, ev.data.token);
                await loadContext(false);
            }
        };
        window.addEventListener("message", onMsg);
        window.open(authUrl, "contel_outlook_sso", "width=520,height=660");
    }

    function bindEvents() {
        $("btn-sso-login").addEventListener("click", startSsoLogin);

        $("login-form").addEventListener("submit", async (ev) => {
            ev.preventDefault();
            const errBox = $("login-error");
            errBox.classList.add("co-hidden");
            const btn = $("login-submit");
            btn.disabled = true;
            try {
                const res = await apiFetch("/contel_outlook/api/login", {
                    login: $("login-email").value.trim(),
                    password: $("login-password").value,
                });
                state.token = res.token;
                localStorage.setItem(TOKEN_KEY, res.token);
                $("login-password").value = "";
                await loadContext(false);
            } catch (err) {
                errBox.textContent = err.message || "Error al iniciar sesión.";
                errBox.classList.remove("co-hidden");
            } finally {
                btn.disabled = false;
            }
        });

        $("btn-logout").addEventListener("click", () => {
            state.token = "";
            state.loggedTicketIds.clear();
            localStorage.removeItem(TOKEN_KEY);
            showScreen("login");
        });

        $("btn-refresh").addEventListener("click", () => {
            state.loggedTicketIds.clear();
            loadContext(state.searchOpen);
        });

        $("btn-create-ticket").addEventListener("click", createTicket);

        ["tab-company", "tab-recent"].forEach((id) => {
            $(id).addEventListener("click", () => {
                state.mode = $(id).dataset.mode;
                localStorage.setItem(MODE_KEY, state.mode);
                renderContext();
            });
        });

        $("btn-toggle-search").addEventListener("click", () => {
            state.searchOpen = !state.searchOpen;
            $("search-panel").classList.toggle("co-hidden", !state.searchOpen);
            $("btn-toggle-search").classList.toggle("is-active", state.searchOpen);
            if (state.searchOpen) {
                $("search-input").focus();
            }
        });

        $("btn-clear-search").addEventListener("click", () => {
            state.searchOpen = false;
            state.searchTerm = "";
            $("search-input").value = "";
            $("search-results").innerHTML = "";
            $("search-panel").classList.add("co-hidden");
            $("btn-toggle-search").classList.remove("is-active");
        });

        let searchTimer = null;
        $("search-input").addEventListener("input", (ev) => {
            clearTimeout(searchTimer);
            const val = ev.target.value;
            searchTimer = setTimeout(() => runSearch(val), 250);
        });
    }

    function initApp() {
        bindEvents();
        if (state.token) {
            loadContext(false);
        } else {
            showScreen("login");
        }
        try {
            if (window.Office && Office.context && Office.context.mailbox) {
                Office.context.mailbox.addHandlerAsync(Office.EventType.ItemChanged, () => {
                    state.loggedTicketIds.clear();
                    loadContext(state.searchOpen);
                });
            }
        } catch (err) {
            console.warn("ItemChanged handler not available:", err);
        }
    }

    if (window.Office && typeof Office.onReady === "function") {
        Office.onReady(() => initApp());
    } else {
        document.addEventListener("DOMContentLoaded", initApp);
    }
})();
