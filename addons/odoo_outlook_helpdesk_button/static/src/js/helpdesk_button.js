/** @odoo-module **/

import { useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { OutlookPanel } from "@odoo_outlook/components/outlook_panel/outlook_panel";

patch(OutlookPanel.prototype, {
    setup() {
        super.setup();
        this.notification = useService("notification");
        this.helpdeskAppendState = useState({
            open: false,
            loading: false,
            submittingId: null,
            searchTerm: "",
            tickets: [],
        });
        this._helpdeskSearchTimer = null;
    },
    _getHelpdeskTicketPayload() {
        const mail = this.props?.mail || {};
        const sender = mail.from || mail.sender || mail.author || {};
        return {
            email_subject: mail.subject || mail.title || "Sin asunto",
            email_body: mail.body || mail.body_html || mail.htmlBody || mail.bodyHtml || mail.preview || "",
            sender_email:
                sender.email ||
                sender.address ||
                mail.from_email ||
                mail.email_from ||
                mail.senderEmail ||
                mail.authorEmail ||
                (typeof mail.from === "string" ? mail.from : ""),
            sender_name:
                sender.name ||
                mail.from_name ||
                mail.senderName ||
                mail.authorName ||
                "",
        };
    },
    _getHelpdeskTicketFallbackUrl(payload) {
        return `/web#model=helpdesk.ticket&view_type=form&default_name=${encodeURIComponent(payload.email_subject || "Sin asunto")}&default_description=${encodeURIComponent(payload.email_body || "")}&default_partner_name=${encodeURIComponent(payload.sender_name || "")}&default_partner_email=${encodeURIComponent(payload.sender_email || "")}`;
    },
    async createHelpdeskTicket() {
        const payload = this._getHelpdeskTicketPayload();
        try {
            const result = await rpc("/odoo_outlook_helpdesk_button/ticket/create", payload);
            if (result?.url) {
                window.open(result.url, "_blank", "noopener");
            }
            this.notification?.add(_t("Ticket creado correctamente desde Outlook."), {
                type: "success",
            });
        } catch (error) {
            console.error("No se pudo crear el ticket desde Outlook", error);
            this.notification?.add(
                _t("No se pudo crear el ticket automáticamente. Se abrirá el formulario precargado."),
                { type: "warning" }
            );
            window.open(this._getHelpdeskTicketFallbackUrl(payload), "_blank", "noopener");
        }
    },
    async toggleHelpdeskAppendPanel() {
        this.helpdeskAppendState.open = !this.helpdeskAppendState.open;
        if (this.helpdeskAppendState.open) {
            await this.searchHelpdeskTickets();
        }
    },
    onHelpdeskSearchInput(ev) {
        this.helpdeskAppendState.searchTerm = ev.target.value;
        if (this._helpdeskSearchTimer) {
            clearTimeout(this._helpdeskSearchTimer);
        }
        this._helpdeskSearchTimer = setTimeout(() => {
            this.searchHelpdeskTickets();
        }, 250);
    },
    async searchHelpdeskTickets() {
        const payload = this._getHelpdeskTicketPayload();
        this.helpdeskAppendState.loading = true;
        try {
            const tickets = await rpc("/odoo_outlook_helpdesk_button/ticket/search", {
                search_term: this.helpdeskAppendState.searchTerm || "",
                sender_email: payload.sender_email || "",
                limit: 12,
            });
            this.helpdeskAppendState.tickets = Array.isArray(tickets) ? tickets : [];
        } catch (error) {
            console.error("No se pudieron buscar casos desde Outlook", error);
            this.notification?.add(_t("No se pudieron cargar los casos."), { type: "danger" });
        } finally {
            this.helpdeskAppendState.loading = false;
        }
    },
    async appendEmailToHelpdeskTicket(ticketId) {
        if (!ticketId || this.helpdeskAppendState.submittingId) {
            return;
        }
        const payload = this._getHelpdeskTicketPayload();
        this.helpdeskAppendState.submittingId = ticketId;
        try {
            const result = await rpc("/odoo_outlook_helpdesk_button/ticket/append", {
                ticket_id: ticketId,
                ...payload,
            });
            this.helpdeskAppendState.open = false;
            this.notification?.add(
                _t("Correo añadido a la descripción de %s.", result?.ticket_number || result?.ticket_name || "caso"),
                { type: "success" }
            );
            if (result?.url) {
                window.open(result.url, "_blank", "noopener");
            }
        } catch (error) {
            console.error("No se pudo añadir el correo al caso", error);
            this.notification?.add(_t("Error al añadir el correo al caso."), { type: "danger" });
        } finally {
            this.helpdeskAppendState.submittingId = null;
        }
    },
});
