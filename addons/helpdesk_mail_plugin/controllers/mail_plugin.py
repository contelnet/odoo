# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import re
import time
from markupsafe import Markup, escape

from odoo import fields, http, tools
from odoo.http import request
from odoo.tools import html2plaintext

from odoo.addons.mail_plugin.controllers import mail_plugin
from .helpdesk_client import find_company_by_email_domain, resolve_ticket_company_for_partner

# Short-lived map (uid, partner_id) -> (ticket_id, timestamp) so clicking the envelope
# directly from Outlook's search results logs the email into the matched ticket too.
_SEARCH_TICKET_MAP = {}
_SEARCH_TICKET_TTL_SECONDS = 600


class MailPluginController(mail_plugin.MailPluginController):

    @http.route('/mail_plugin/partner/search', type="json", auth="outlook", cors="*")
    def res_partners_search(self, search_term, limit=30, **kwargs):
        result = super().res_partners_search(search_term, limit=limit, **kwargs)
        query = (search_term or "").strip()
        if not query or not request.env['helpdesk.ticket'].has_access('read'):
            return result

        tickets = request.env['helpdesk.ticket'].search(
            [
                ('active', '=', True),
                '|',
                ('name', 'ilike', query),
                ('number', 'ilike', query),
            ],
            order='closed asc, write_date desc, id desc',
            limit=10,
        )
        if not tickets:
            return result

        now_ts = time.time()
        # Prune stale entries
        for k, (_tid, ts) in list(_SEARCH_TICKET_MAP.items()):
            if now_ts - ts > _SEARCH_TICKET_TTL_SECONDS:
                _SEARCH_TICKET_MAP.pop(k, None)

        existing_partners = result.get("partners") or []
        seen_ids = set()
        ticket_partners = []
        for ticket in tickets:
            target = ticket.customer_id or ticket.partner_id
            if not target or target.id in seen_ids:
                continue
            seen_ids.add(target.id)
            _SEARCH_TICKET_MAP[(request.env.uid, target.id)] = (ticket.id, now_ts)
            pdata = self._get_partner_data(target)
            ticket_label = f"[{ticket.number}] {ticket.name}" if ticket.number else ticket.name
            pdata['name'] = f"{ticket_label} ({target.name})"
            ticket_partners.append(pdata)

        merged = ticket_partners + [p for p in existing_partners if p.get('id') not in seen_ids]
        return {"partners": merged[:limit]}

    def _find_existing_company(self, email):
        company = find_company_by_email_domain(request.env, email)
        if company:
            return company
        return super()._find_existing_company(email)

    def _format_outlook_ticket_row(self, ticket, is_company_match=False):
        code = f"[{ticket.number}] " if ticket.number else ""
        if is_company_match:
            prefix = "★ "
            suffix = ""
        else:
            prefix = "[Reciente] "
            suffix = f" · {ticket.customer_id.name}" if ticket.customer_id else ""
        return {
            'ticket_id': ticket.id,
            'number': ticket.number,
            'name': f"{prefix}{code}{ticket.name}{suffix}",
            'team_name': ticket.team_id.name,
            'stage_name': ticket.stage_id.name,
            'priority': ticket.priority,
        }

    def _fetch_partner_tickets(self, partner=None, limit=12, offset=0):
        Ticket = request.env['helpdesk.ticket']
        rows = []
        seen_ids = set()

        if partner and offset == 0:
            company_partner = resolve_ticket_company_for_partner(request.env, partner, link_parent=False)
            if company_partner:
                partner_domain = [('active', '=', True), '|', ('partner_id', '=', partner.id), ('customer_id', '=', company_partner.id)]
            else:
                partner_domain = [('active', '=', True), ('partner_id', '=', partner.id)]
            company_tickets = Ticket.search(
                partner_domain,
                limit=min(5, limit),
                order='closed asc, create_date desc, id desc',
            )
            for t in company_tickets:
                seen_ids.add(t.id)
                rows.append(self._format_outlook_ticket_row(t, is_company_match=True))

        remaining = max(limit - len(rows), 0)
        if remaining > 0:
            recent_domain = [('active', '=', True)]
            if seen_ids:
                recent_domain.append(('id', 'not in', list(seen_ids)))
            recent_tickets = Ticket.search(
                recent_domain,
                offset=offset,
                limit=remaining,
                order='closed asc, create_date desc, id desc',
            )
            for t in recent_tickets:
                rows.append(self._format_outlook_ticket_row(t, is_company_match=False))

        return rows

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
        if not res_id or not message:
            return result
        if model == 'helpdesk.ticket':
            ticket = request.env['helpdesk.ticket'].browse(int(res_id)).exists()
            self._append_logged_mail_to_ticket_description(ticket, message)
        elif model == 'res.partner':
            entry = _SEARCH_TICKET_MAP.get((request.env.uid, int(res_id)))
            if entry and (time.time() - entry[1]) <= _SEARCH_TICKET_TTL_SECONDS:
                ticket = request.env['helpdesk.ticket'].browse(entry[0]).exists()
                if ticket:
                    self._append_logged_mail_to_ticket_description(ticket, message)
                    ticket.message_post(body=Markup(message))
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
