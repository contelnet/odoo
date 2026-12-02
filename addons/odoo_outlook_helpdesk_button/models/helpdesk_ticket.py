import re
from urllib.parse import urlparse

from markupsafe import Markup, escape
from odoo import _, api, fields, models, tools
from odoo.exceptions import AccessError, UserError
from odoo.tools import html2plaintext, plaintext2html

_PUBLIC_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "hotmail.com",
        "hotmail.es",
        "outlook.com",
        "outlook.es",
        "live.com",
        "live.es",
        "msn.com",
        "yahoo.com",
        "yahoo.es",
        "icloud.com",
        "me.com",
        "mac.com",
        "proton.me",
        "protonmail.com",
        "telefonica.net",
        "movistar.es",
        "orange.es",
        "vodafone.es",
        "gmx.com",
        "gmx.es",
        "aol.com",
        "mail.com",
        "yandex.com",
        "zoho.com",
    }
)


class HelpdeskTicket(models.Model):
    _inherit = "helpdesk.ticket"

    @api.model
    def _find_company_by_email_domain(self, normalized_email):
        Partner = self.env["res.partner"]
        if not normalized_email:
            return Partner
        domain = (tools.email_domain_extract(normalized_email) or "").strip().lower()
        if not domain or domain in _PUBLIC_EMAIL_DOMAINS:
            return Partner

        company = Partner.search(
            [
                ("is_company", "=", True),
                ("active", "=", True),
                "|",
                ("email_normalized", "=ilike", f"%@{domain}"),
                ("email", "=ilike", f"%@{domain}"),
            ],
            order="customer_rank desc, id asc",
            limit=1,
        )
        if company:
            return company

        website_candidates = Partner.search(
            [
                ("is_company", "=", True),
                ("active", "=", True),
                ("website", "ilike", domain),
            ],
            order="customer_rank desc, id asc",
            limit=20,
        )
        for candidate in website_candidates:
            raw = (candidate.website or "").strip().lower()
            if "://" not in raw:
                raw = f"https://{raw}"
            host = (urlparse(raw).hostname or "").strip().lower()
            if host.startswith("www."):
                host = host[4:]
            if host and (host == domain or host.endswith(f".{domain}")):
                return candidate

        sibling = Partner.search(
            [
                ("is_company", "=", False),
                ("parent_id.is_company", "=", True),
                ("parent_id.active", "=", True),
                "|",
                ("email_normalized", "=ilike", f"%@{domain}"),
                ("email", "=ilike", f"%@{domain}"),
            ],
            order="id asc",
            limit=1,
        )
        if sibling and sibling.parent_id:
            return sibling.parent_id

        return Partner

    @api.model
    def create_from_outlook_payload(
        self,
        email_subject=None,
        email_body=None,
        sender_email=None,
        sender_name=None,
        recipient_display=None,
        internet_message_id=None,
    ):
        self.check_access_rights("create")

        parsed_name, parsed_email = tools.parse_contact_from_email(sender_email or "")
        normalized_email = tools.email_normalize(parsed_email or sender_email or "")
        display_name = (sender_name or parsed_name or "").strip()

        partner = self.env["res.partner"]
        if normalized_email:
            partner = self.env["res.partner"].search(
                [
                    "|",
                    ("email_normalized", "=", normalized_email),
                    ("email", "=ilike", normalized_email),
                ],
                limit=1,
            )

        company_partner = self.env["res.partner"]
        if partner and partner.is_company:
            company_partner = partner
        elif partner and partner.parent_id and partner.parent_id.is_company:
            company_partner = partner.parent_id
        else:
            company_partner = self._find_company_by_email_domain(
                (partner.email_normalized or partner.email) if partner else normalized_email
            )
            if partner and not partner.is_company and not partner.parent_id and company_partner:
                try:
                    partner.check_access("write")
                    partner.write({"parent_id": company_partner.id})
                except AccessError:
                    pass

        company = (
            (partner.company_id if partner else False)
            or (company_partner.company_id if company_partner else False)
            or self.env.company
        )
        team = self.env.user.helpdesk_team_ids.sorted(lambda team_rec: (team_rec.sequence, team_rec.id))[:1]
        channel = self.env.ref("helpdesk_mgmt.helpdesk_ticket_channel_email", raise_if_not_found=False)

        subject = re.sub(r"[*_`]+", "", html2plaintext(email_subject or "")).strip() or _("Caso creado desde Outlook")
        body = (email_body or "").strip()
        if body and "<" not in body:
            body = plaintext2html(body)
        body = body or plaintext2html(_("Correo recibido desde Outlook sin contenido visible."))

        partner_email = partner.email or normalized_email or False
        partner_label = display_name or partner.name or normalized_email or _("Contacto Outlook")

        values = {
            "name": subject,
            "description": _("<p>Caso creado desde Outlook (ver correo en «Correos añadidos»).</p>"),
            "company_id": company.id,
            "channel_id": channel.id if channel else False,
            "partner_name": partner_label,
            "partner_email": partner_email,
            "caller_name": partner_label,
        }
        if team:
            values["team_id"] = team.id
        if company_partner:
            values["customer_id"] = company_partner.id
        if partner and not partner.is_company:
            values["partner_id"] = partner.id

        ticket = self.with_company(company).create(values)
        if hasattr(ticket, "_append_outlook_email"):
            ticket._append_outlook_email(
                subject=subject,
                body_html=body,
                sender_label=partner_label,
                sender_email=partner_email,
                recipient_display=recipient_display,
                internet_message_id=internet_message_id,
            )
        ticket.message_post(
            body=plaintext2html(
                _("Caso creado automáticamente desde Outlook.")
            ),
            subtype_xmlid="mail.mt_note",
        )
        return ticket

    @api.model
    def _resolve_outlook_sender(self, sender_email=None, sender_name=None):
        parsed_name, parsed_email = tools.parse_contact_from_email(sender_email or "")
        normalized_email = tools.email_normalize(parsed_email or sender_email or "")
        display_name = (sender_name or parsed_name or "").strip()

        partner = self.env["res.partner"]
        if normalized_email:
            partner = self.env["res.partner"].search(
                [
                    "|",
                    ("email_normalized", "=", normalized_email),
                    ("email", "=ilike", normalized_email),
                ],
                limit=1,
            )

        company_partner = self.env["res.partner"]
        if partner and partner.is_company:
            company_partner = partner
        elif partner and partner.parent_id and partner.parent_id.is_company:
            company_partner = partner.parent_id
        else:
            company_partner = self._find_company_by_email_domain(
                (partner.email_normalized or partner.email) if partner else normalized_email
            )

        return partner, company_partner, normalized_email, display_name

    @api.model
    def search_tickets_for_outlook(self, search_term="", sender_email=None, limit=12):
        self.check_access_rights("read")
        query = (search_term or "").strip()
        partner, company_partner, normalized_email, _name = self._resolve_outlook_sender(
            sender_email=sender_email
        )

        domain = [("active", "=", True)]
        if query:
            domain.extend(
                [
                    "|",
                    "|",
                    "|",
                    ("number", "ilike", query),
                    ("name", "ilike", query),
                    ("customer_id.name", "ilike", query),
                    ("partner_email", "ilike", query),
                ]
            )
        else:
            sender_or = []
            if company_partner:
                sender_or.append(("customer_id", "=", company_partner.id))
            if partner:
                sender_or.append(("partner_id", "=", partner.id))
            if normalized_email:
                sender_or.append(("partner_email", "=ilike", normalized_email))
            if sender_or:
                or_domain = ["|"] * (len(sender_or) - 1) + sender_or
                domain.extend(or_domain)
            domain.append(("closed", "=", False))

        tickets = self.search(domain, order="closed asc, write_date desc, id desc", limit=limit)
        return [
            {
                "id": t.id,
                "number": t.number or "",
                "name": t.name or "",
                "customer_name": t.customer_id.name or t.partner_id.name or t.partner_name or "",
                "stage_name": t.stage_id.name or "",
                "closed": bool(t.closed),
            }
            for t in tickets
        ]

    @api.model
    def append_from_outlook_payload(
        self,
        ticket_id,
        email_subject=None,
        email_body=None,
        sender_email=None,
        sender_name=None,
        recipient_display=None,
        internet_message_id=None,
    ):
        self.check_access_rights("write")
        ticket = self.browse(int(ticket_id)).exists()
        if not ticket:
            raise UserError(_("No se ha encontrado el caso seleccionado."))
        ticket.check_access_rule("write")

        partner, _company_partner, normalized_email, display_name = self._resolve_outlook_sender(
            sender_email=sender_email, sender_name=sender_name
        )
        sender_label = display_name or (partner.name if partner else "") or normalized_email or _("Remitente desconocido")
        sender_addr = normalized_email or (partner.email if partner else "") or ""
        subject = re.sub(r"[*_`]+", "", html2plaintext(email_subject or "")).strip() or _("Sin asunto")

        ticket._append_outlook_email(
            subject=subject,
            body_html=email_body,
            sender_label=sender_label,
            sender_email=sender_addr,
            recipient_display=recipient_display,
            internet_message_id=internet_message_id,
        )
        sender_display = f"{escape(sender_label)} &lt;{escape(sender_addr)}&gt;" if sender_addr else escape(sender_label)
        ticket.message_post(
            body=Markup(
                "<p><strong>Correo añadido desde Outlook</strong> "
                "(De: {sender} · Asunto: {subject}).</p>"
            ).format(sender=Markup(sender_display), subject=escape(subject)),
            subtype_xmlid="mail.mt_note",
        )
        return ticket
