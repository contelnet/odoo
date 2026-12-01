import re
from urllib.parse import urlparse

from odoo import _, api, models, tools
from odoo.exceptions import AccessError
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
    def create_from_outlook_payload(self, email_subject=None, email_body=None, sender_email=None, sender_name=None):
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
            "description": body,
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
        ticket.message_post(
            body=plaintext2html(
                _("Caso creado automáticamente desde Outlook.")
            ),
            subtype_xmlid="mail.mt_note",
        )
        return ticket
