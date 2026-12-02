# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import re
from markupsafe import Markup, escape

from odoo import fields, http, tools
from odoo.http import request
from odoo.tools import html2plaintext

from odoo.addons.mail_plugin.controllers import mail_plugin
from .helpdesk_client import find_company_by_email_domain, resolve_ticket_company_for_partner


class MailPluginController(mail_plugin.MailPluginController):

    def _find_existing_company(self, email):
        company = find_company_by_email_domain(request.env, email)
        if company:
            return company
        return super()._find_existing_company(email)

    def _fetch_partner_tickets(self, partner, limit=10, offset=0):
        Ticket = request.env['helpdesk.ticket']
        company_partner = resolve_ticket_company_for_partner(request.env, partner, link_parent=False)
        if company_partner:
            domain = ['|', ('partner_id', '=', partner.id), ('customer_id', '=', company_partner.id)]
        else:
            domain = [('partner_id', '=', partner.id)]
        tickets = Ticket.search(domain, offset=offset, limit=limit, order='closed asc, write_date desc, id desc')
        return [
            {
                'ticket_id': ticket.id,
                'number': ticket.number,
                'name': (
                    f"[{ticket.number}] {ticket.name}"
                    + (f" ({ticket.stage_id.name})" if ticket.stage_id else "")
                ) if ticket.number else ticket.name,
                'team_name': ticket.team_id.name,
                'stage_name': ticket.stage_id.name,
                'priority': ticket.priority,
            }
            for ticket in tickets
        ]

    def _get_contact_data(self, partner):
        contact_values = super()._get_contact_data(partner)

        if partner and not partner.is_company and not partner.parent_id:
            inferred_company = find_company_by_email_domain(
                request.env, partner.email_normalized or partner.email
            )
            if inferred_company and isinstance(contact_values.get('partner'), dict):
                contact_values['partner']['company'] = self._get_company_data(inferred_company)

        can_read_tickets = request.env['helpdesk.ticket'].has_access('read')
        can_create_tickets = request.env['helpdesk.ticket'].has_access('create')
        can_read_teams = request.env['helpdesk.ticket.team'].has_access('read')

        if not can_read_tickets:
            return contact_values

        if not partner:
            contact_values['tickets'] = []
        else:
            contact_values['tickets'] = self._fetch_partner_tickets(partner)

        contact_values['can_create_helpdesk_ticket'] = can_create_tickets
        contact_values['can_select_helpdesk_team'] = can_read_teams
        return contact_values

    @staticmethod
    def _extract_logged_mail_parts(message):
        raw = str(message or "")
        sender_label = ""
        sender_email = ""
        cleaned_html = raw

        # mail_plugin may prefix logged emails with De:/From: inside <div>, <p>, <span>, or before <br/>
        header_patterns = (
            r"^\s*<(?:div|p)[^>]*>\s*(?:<[^>]+>\s*)*(?:De|From)\s*:\s*([^<\r\n]+?)(?:\s*</[^>]+>\s*)*</(?:div|p)>\s*",
            r"^\s*(?:<(?:div|p|span)[^>]*>\s*)*(?:De|From)\s*:\s*([^<\r\n]+?)\s*(?:<br\s*/?>|\r?\n)\s*",
        )
        for pat in header_patterns:
            m = re.match(pat, raw, flags=re.IGNORECASE)
            if m:
                sender_raw = m.group(1).strip()
                parsed_name, parsed_email = tools.parse_contact_from_email(sender_raw)
                sender_email = tools.email_normalize(parsed_email or sender_raw) or ""
                sender_label = (parsed_name or sender_raw).strip()
                cleaned_html = raw[m.end():].strip() or raw
                break

        # Extract a distinctive body snippet (skipping De:/From: lines and generic greetings)
        plain_lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in html2plaintext(cleaned_html).splitlines()
        ]
        greetings = ("buenos días", "buenos dias", "buenas tardes", "buenas noches", "hola", "estimado", "estimada")
        body_snippet = ""
        for line in plain_lines:
            if not line or len(line) < 12:
                continue
            low = line.lower().rstrip(",.!:")
            if low.startswith("de:") or low.startswith("from:") or low.startswith("para:") or low.startswith("to:"):
                if not sender_email:
                    maybe_email = tools.email_normalize(line.split(":", 1)[1].strip())
                    if maybe_email:
                        sender_email = maybe_email
                        sender_label = sender_label or maybe_email
                continue
            if any(low == g or low.startswith(g + " ") for g in greetings) and len(line) < 35:
                continue
            body_snippet = line[:65].strip()
            break
        if not body_snippet:
            for line in plain_lines:
                low = line.lower()
                if line and not low.startswith("de:") and not low.startswith("from:"):
                    body_snippet = line[:65].strip()
                    break

        return sender_label, sender_email, cleaned_html, body_snippet

    def _append_logged_mail_to_ticket_description(self, ticket, message):
        if not ticket or not ticket.exists() or not message:
            return
        sender_label, sender_email, cleaned_html, body_snippet = self._extract_logged_mail_parts(message)
        ticket._append_outlook_email(
            subject=None,
            body_html=cleaned_html,
            sender_label=sender_label or None,
            sender_email=sender_email or None,
            body_snippet=body_snippet or None,
        )

    @http.route('/mail_plugin/log_mail_content', type="json", auth="outlook", cors="*")
    def log_mail_content(self, model, res_id, message, attachments=None):
        result = super().log_mail_content(model, res_id, message, attachments=attachments)
        if model == 'helpdesk.ticket' and res_id and message:
            ticket = request.env['helpdesk.ticket'].browse(int(res_id)).exists()
            self._append_logged_mail_to_ticket_description(ticket, message)
        return result

    def _mail_content_logging_models_whitelist(self):
        models_whitelist = super()._mail_content_logging_models_whitelist()
        if not request.env['helpdesk.ticket'].has_access('write'):
            return models_whitelist
        return models_whitelist + ['helpdesk.ticket']

    def _translation_modules_whitelist(self):
        modules_whitelist = super()._translation_modules_whitelist()
        if not request.env['helpdesk.ticket'].has_access('read'):
            return modules_whitelist
        return modules_whitelist + ['helpdesk_mail_plugin']
