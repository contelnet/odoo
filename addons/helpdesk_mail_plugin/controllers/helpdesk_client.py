# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from urllib.parse import urlparse

from odoo import _, http, tools
from odoo.addons.iap.tools import iap_tools
from odoo.exceptions import AccessError
from odoo.http import request
from odoo.tools import html2plaintext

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


def _extract_corporate_domain(email):
    normalized = tools.email_normalize(email or "")
    if not normalized:
        return False
    domain = (tools.email_domain_extract(normalized) or "").strip().lower()
    if not domain:
        return False
    if (
        domain in _PUBLIC_EMAIL_DOMAINS
        or domain in getattr(iap_tools, "_MAIL_PROVIDERS", ())
        or domain in getattr(iap_tools, "_MAIL_DOMAIN_BLACKLIST", ())
    ):
        return False
    return domain


def _normalize_website_host(website):
    raw = (website or "").strip().lower()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    host = (urlparse(raw).hostname or "").strip().lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def find_company_by_email_domain(env, email):
    """Resolve an active company (res.partner with is_company=True) from a corporate email domain."""
    Partner = env["res.partner"]
    domain = _extract_corporate_domain(email)
    if not domain:
        return Partner

    # 1. Company whose own email matches @domain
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

    # 2. Company whose website host matches domain (exact host or subdomain)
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
        host = _normalize_website_host(candidate.website)
        if host and (host == domain or host.endswith(f".{domain}")):
            return candidate

    # 3. Sibling contact with @domain already linked to an active company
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


def resolve_ticket_company_for_partner(env, partner, link_parent=True):
    """Return the company (is_company=True) for a partner, falling back to email-domain matching."""
    Partner = env["res.partner"]
    if not partner:
        return Partner
    if partner.is_company:
        return partner
    if partner.parent_id and partner.parent_id.is_company:
        return partner.parent_id

    company = find_company_by_email_domain(env, partner.email_normalized or partner.email)
    if company and link_parent and not partner.parent_id:
        try:
            partner.check_access("write")
            partner.write({"parent_id": company.id})
        except AccessError:
            pass
    return company


class HelpdeskClient(http.Controller):

    def _get_default_team(self):
        user_teams = request.env.user.helpdesk_team_ids.filtered(lambda team: team.active)
        if user_teams:
            return user_teams.sorted(lambda team: (team.sequence, team.id))[:1]
        return request.env['helpdesk.ticket.team'].search([('active', '=', True)], order='sequence, id', limit=1)

    def _prepare_ticket_values(self, partner, email_subject, email_body, team=False):
        channel = request.env.ref('helpdesk_mgmt.helpdesk_ticket_channel_email', raise_if_not_found=False)
        company_partner = resolve_ticket_company_for_partner(request.env, partner, link_parent=True)
        subject = html2plaintext(email_subject or '').strip() or _('Ticket for %s', partner.name)
        values = {
            'name': subject,
            'description': _('<p>Caso creado desde Outlook (ver correo en «Correos añadidos»).</p>'),
            'channel_id': channel.id if channel else False,
            'partner_name': partner.name,
            'partner_email': partner.email,
        }
        if partner.is_company:
            values['customer_id'] = partner.id
        else:
            values['partner_id'] = partner.id
            values['customer_id'] = company_partner.id if company_partner else False
        if team:
            values['team_id'] = team.id
            if team.company_id:
                values['company_id'] = team.company_id.id
        return values

    def _get_ticket_url(self, ticket):
        base_url = request.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        return f"{base_url}/web#id={ticket.id}&model=helpdesk.ticket&view_type=form" if base_url else ''

    @http.route('/mail_plugin/helpdesk/team/search', type='json', auth='outlook', cors='*')
    def helpdesk_team_search(self, search_term='', limit=5):
        domain = [('active', '=', True)]
        if search_term:
            domain.append(('name', 'ilike', search_term))
        teams = request.env['helpdesk.ticket.team'].search(domain, limit=limit, order='sequence, id')
        return [
            {
                'team_id': team.id,
                'name': team.complete_name,
                'company_id': team.company_id.id,
            }
            for team in teams
        ]

    @http.route('/mail_plugin/ticket/create', type='json', auth='outlook', cors='*')
    def ticket_create(self, partner_id, email_body, email_subject=None, team_id=None):
        partner = request.env['res.partner'].browse(partner_id).exists()
        if not partner:
            return {'error': 'partner_not_found'}

        team = request.env['helpdesk.ticket.team'].browse(team_id).exists() if team_id else self._get_default_team()
        values = self._prepare_ticket_values(partner, email_subject, email_body, team=team)
        ticket = request.env['helpdesk.ticket'].with_company(values.get('company_id') or request.env.company.id).create(values)
        if hasattr(ticket, '_append_outlook_email'):
            ticket._append_outlook_email(
                subject=email_subject or ticket.name,
                body_html=email_body,
                sender_label=partner.name,
                sender_email=partner.email,
            )
        return {
            'ticket_id': ticket.id,
            'name': ticket.name,
            'number': ticket.number,
            'url': self._get_ticket_url(ticket),
        }

    @http.route('/mail_client_extension/ticket/get_by_partner_id', type='json', auth='outlook', cors='*')
    def ticket_get_by_partner_id(self, partner=None, limit=12, offset=0, **kwargs):
        Ticket = request.env['helpdesk.ticket']
        partner_record = request.env['res.partner'].browse(partner).exists() if partner else request.env['res.partner']
        rows = []
        seen_ids = set()

        def _fmt(t, is_company_match):
            code = f"[{t.number}] " if t.number else ""
            if is_company_match:
                prefix, suffix = "★ ", ""
            else:
                prefix = "[Reciente] "
                suffix = f" · {t.customer_id.name}" if t.customer_id else ""
            return {
                'ticket_id': t.id,
                'number': t.number,
                'name': f"{prefix}{code}{t.name}{suffix}",
                'team_name': t.team_id.name,
                'stage_name': t.stage_id.name,
                'priority': t.priority,
            }

        if partner_record and offset == 0:
            company_partner = resolve_ticket_company_for_partner(request.env, partner_record, link_parent=False)
            if company_partner:
                p_domain = [('active', '=', True), '|', ('partner_id', '=', partner_record.id), ('customer_id', '=', company_partner.id)]
            else:
                p_domain = [('active', '=', True), ('partner_id', '=', partner_record.id)]
            for t in Ticket.search(p_domain, limit=min(5, limit), order='closed asc, create_date desc, id desc'):
                seen_ids.add(t.id)
                rows.append(_fmt(t, True))

        remaining = max(limit - len(rows), 0)
        if remaining > 0:
            r_domain = [('active', '=', True)]
            if seen_ids:
                r_domain.append(('id', 'not in', list(seen_ids)))
            for t in Ticket.search(r_domain, offset=offset, limit=remaining, order='closed asc, create_date desc, id desc'):
                rows.append(_fmt(t, False))

        return {'tickets': rows}

    @http.route('/mail_client_extension/ticket/open', type='http', auth='user')
    def helpdesk_ticket_open(self, ticket_id):
        action = request.env.ref('helpdesk_mail_plugin.helpdesk_ticket_action_form_edit')
        return request.redirect(f'/odoo/action-{action.id}/{int(ticket_id)}?edit=1')
