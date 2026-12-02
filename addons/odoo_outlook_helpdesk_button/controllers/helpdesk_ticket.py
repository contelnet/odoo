from odoo import http
from odoo.http import request


class OutlookHelpdeskTicketController(http.Controller):
    @http.route(
        "/odoo_outlook_helpdesk_button/ticket/create",
        type="json",
        auth="user",
    )
    def create_helpdesk_ticket(self, email_subject=None, email_body=None, sender_email=None, sender_name=None):
        ticket = request.env["helpdesk.ticket"].create_from_outlook_payload(
            email_subject=email_subject,
            email_body=email_body,
            sender_email=sender_email,
            sender_name=sender_name,
        )
        base_url = request.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
        return {
            "ticket_id": ticket.id,
            "ticket_name": ticket.name,
            "url": f"{base_url}/web#id={ticket.id}&model=helpdesk.ticket&view_type=form",
        }

    @http.route(
        "/odoo_outlook_helpdesk_button/ticket/search",
        type="json",
        auth="user",
    )
    def search_helpdesk_tickets(self, search_term="", sender_email=None, limit=12):
        return request.env["helpdesk.ticket"].search_tickets_for_outlook(
            search_term=search_term,
            sender_email=sender_email,
            limit=limit,
        )

    @http.route(
        "/odoo_outlook_helpdesk_button/ticket/append",
        type="json",
        auth="user",
    )
    def append_helpdesk_ticket(
        self, ticket_id, email_subject=None, email_body=None, sender_email=None, sender_name=None
    ):
        ticket = request.env["helpdesk.ticket"].append_from_outlook_payload(
            ticket_id=ticket_id,
            email_subject=email_subject,
            email_body=email_body,
            sender_email=sender_email,
            sender_name=sender_name,
        )
        base_url = request.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
        return {
            "ticket_id": ticket.id,
            "ticket_number": ticket.number,
            "ticket_name": ticket.name,
            "url": f"{base_url}/web#id={ticket.id}&model=helpdesk.ticket&view_type=form",
        }
