import datetime
import json
import logging

from markupsafe import Markup

from odoo import _, http, tools
from odoo.exceptions import AccessDenied
from odoo.http import request
from odoo.tools import html2plaintext

from odoo.addons.helpdesk_mail_plugin.controllers.helpdesk_client import (
    find_company_by_email_domain,
    resolve_ticket_company_for_partner,
)

_logger = logging.getLogger(__name__)

_API_SCOPE = "odoo.plugin.outlook"


class ContelOutlookAddinController(http.Controller):

    def _get_https_base_url(self):
        host_url = (request.httprequest.host_url or "").rstrip("/")
        if host_url.startswith("http://") and not ("localhost" in host_url or "127.0.0.1" in host_url):
            host_url = "https://" + host_url[len("http://"):]
        return host_url

    def _authenticate_token(self):
        """Validate Bearer token from Authorization header against res.users.apikeys."""
        auth_header = request.httprequest.headers.get("Authorization") or ""
        token = ""
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
        if not token:
            return False
        uid = request.env["res.users.apikeys"]._check_credentials(scope=_API_SCOPE, key=token)
        if not uid:
            return False
        request.update_env(user=uid)
        return request.env.user

    def _json_response(self, payload, status=200):
        return request.make_response(
            json.dumps(payload, ensure_ascii=False),
            headers=[
                ("Content-Type", "application/json; charset=utf-8"),
                ("Cache-Control", "no-store"),
            ],
            status=status,
        )

    def _parse_json_body(self):
        try:
            raw = request.httprequest.get_data(as_text=True) or "{}"
            return json.loads(raw)
        except Exception:
            return {}

    def _format_ticket(self, ticket):
        base_url = request.env["ir.config_parameter"].sudo().get_param("web.base.url") or self._get_https_base_url()
        return {
            "id": ticket.id,
            "number": ticket.number or "",
            "name": ticket.name or "",
            "customer_name": ticket.customer_id.name if ticket.customer_id else "",
            "partner_name": ticket.partner_id.name if ticket.partner_id else (ticket.partner_name or ""),
            "stage_name": ticket.stage_id.name if ticket.stage_id else "",
            "closed": bool(ticket.closed),
            "url": f"{base_url}/web#id={ticket.id}&model=helpdesk.ticket&view_type=form",
        }

    def _resolve_sender_partner_and_company(self, email):
        normalized = tools.email_normalize(email or "")
        Partner = request.env["res.partner"]
        partner = Partner
        if normalized:
            partner = Partner.search(
                ["|", ("email_normalized", "=", normalized), ("email", "=ilike", normalized)],
                limit=1,
            )
        if partner:
            company = resolve_ticket_company_for_partner(request.env, partner, link_parent=False)
        else:
            company = find_company_by_email_domain(request.env, normalized) if normalized else Partner
        return partner, company, normalized

    # ------------------------------------------------------------------
    # Manifest & Taskpane
    # ------------------------------------------------------------------
    @http.route("/contel_outlook/manifest.xml", type="http", auth="none", csrf=False, cors="*")
    def manifest_xml(self):
        base_url = self._get_https_base_url()
        icon_url = f"{base_url}/contel_outlook_addin/static/src/icon-64.png"
        taskpane_url = f"{base_url}/contel_outlook/taskpane"
        xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<OfficeApp
  xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
  xmlns:mailappor="http://schemas.microsoft.com/office/mailappversionoverrides/1.0"
  xsi:type="MailApp">
  <Id>c0a81e72-4b9f-4e1a-9d61-2f8b5a7c1801</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>Contelnet</ProviderName>
  <DefaultLocale>es-ES</DefaultLocale>
  <DisplayName DefaultValue="Contelnet Odoo"/>
  <Description DefaultValue="Gestion de casos de Helpdesk Contelnet directamente desde Outlook."/>
  <IconUrl DefaultValue="{icon_url}"/>
  <HighResolutionIconUrl DefaultValue="{icon_url}"/>
  <SupportUrl DefaultValue="{base_url}"/>
  <AppDomains>
    <AppDomain>{base_url}</AppDomain>
    <AppDomain>https://login.microsoftonline.com</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Mailbox"/>
  </Hosts>
  <Requirements>
    <Sets>
      <Set Name="Mailbox" MinVersion="1.1"/>
    </Sets>
  </Requirements>
  <FormSettings>
    <Form xsi:type="ItemRead">
      <DesktopSettings>
        <SourceLocation DefaultValue="{taskpane_url}"/>
        <RequestedHeight>450</RequestedHeight>
      </DesktopSettings>
    </Form>
  </FormSettings>
  <Permissions>ReadItem</Permissions>
  <Rule xsi:type="RuleCollection" Mode="Or">
    <Rule xsi:type="ItemIs" ItemType="Message" FormType="Read"/>
  </Rule>
  <DisableEntityHighlighting>false</DisableEntityHighlighting>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/mailappversionoverrides" xsi:type="VersionOverridesV1_0">
    <VersionOverrides xmlns="http://schemas.microsoft.com/office/mailappversionoverrides/1.1" xsi:type="VersionOverridesV1_1">
      <Requirements>
        <bt:Sets DefaultMinVersion="1.3">
          <bt:Set Name="Mailbox"/>
        </bt:Sets>
      </Requirements>
      <Hosts>
        <Host xsi:type="MailHost">
          <DesktopFormFactor>
            <ExtensionPoint xsi:type="MessageReadCommandSurface">
              <OfficeTab id="TabDefault">
                <Group id="contelReadGroup">
                  <Label resid="GroupLabel"/>
                  <Control xsi:type="Button" id="contelOpenTaskpane">
                    <Label resid="TaskpaneButton.Label"/>
                    <Supertip>
                      <Title resid="TaskpaneButton.Label"/>
                      <Description resid="TaskpaneButton.Tooltip"/>
                    </Supertip>
                    <Icon>
                      <bt:Image size="16" resid="Icon.16x16"/>
                      <bt:Image size="32" resid="Icon.32x32"/>
                      <bt:Image size="80" resid="Icon.80x80"/>
                    </Icon>
                    <Action xsi:type="ShowTaskpane">
                      <SourceLocation resid="Taskpane.Url"/>
                      <SupportsPinning>true</SupportsPinning>
                    </Action>
                  </Control>
                </Group>
              </OfficeTab>
            </ExtensionPoint>
          </DesktopFormFactor>
        </Host>
      </Hosts>
      <Resources>
        <bt:Images>
          <bt:Image id="Icon.16x16" DefaultValue="{icon_url}"/>
          <bt:Image id="Icon.32x32" DefaultValue="{icon_url}"/>
          <bt:Image id="Icon.80x80" DefaultValue="{icon_url}"/>
        </bt:Images>
        <bt:Urls>
          <bt:Url id="Taskpane.Url" DefaultValue="{taskpane_url}"/>
        </bt:Urls>
        <bt:ShortStrings>
          <bt:String id="GroupLabel" DefaultValue="Contelnet Odoo"/>
          <bt:String id="TaskpaneButton.Label" DefaultValue="Contelnet Odoo"/>
        </bt:ShortStrings>
        <bt:LongStrings>
          <bt:String id="TaskpaneButton.Tooltip" DefaultValue="Abrir panel de Helpdesk Contelnet para crear o enlazar correos a casos."/>
        </bt:LongStrings>
      </Resources>
    </VersionOverrides>
  </VersionOverrides>
</OfficeApp>
"""
        return request.make_response(
            xml,
            headers=[
                ("Content-Type", "application/xml; charset=utf-8"),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route("/contel_outlook/taskpane", type="http", auth="none", csrf=False, cors="*")
    def taskpane(self, **kwargs):
        resp = request.render(
            "contel_outlook_addin.taskpane_page",
            {
                "base_url": self._get_https_base_url(),
                "asset_ver": "20261203v2",
            },
        )
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return resp

    @http.route("/contel_outlook/auth_start", type="http", auth="user", csrf=False)
    def auth_start(self):
        """After Odoo login (including Microsoft 365 OAuth), mint API token and pass it to the Outlook taskpane."""
        user = request.env.user
        token = request.env["res.users.apikeys"]._generate(
            _API_SCOPE,
            f"Contel Outlook SSO ({user.login})",
            datetime.datetime.now() + datetime.timedelta(days=365),
        )
        payload_json = json.dumps({"token": token, "user_name": user.name}, ensure_ascii=False)
        html = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8"/>
  <title>Conectado a Odoo</title>
  <script src="https://appsforoffice.microsoft.com/lib/1/hosted/office.js" type="text/javascript"></script>
</head>
<body style="font-family: 'Segoe UI', Arial, sans-serif; text-align: center; padding: 36px 20px; color: #1e293b;">
  <h3 style="color: #714b67; margin-bottom: 8px;">¡Sesión iniciada!</h3>
  <p style="font-size: 13px; color: #64748b;">Conectando con el panel de Outlook...</p>
  <script>
    (function () {{
      var data = {payload_json};
      try {{ localStorage.setItem("contel_outlook_api_token_v1", data.token); }} catch (e) {{}}
      function sendToParent() {{
        try {{
          if (window.Office && Office.context && Office.context.ui && typeof Office.context.ui.messageParent === "function") {{
            Office.context.ui.messageParent(JSON.stringify(data));
            return;
          }}
        }} catch (e) {{}}
        try {{
          if (window.opener) {{
            window.opener.postMessage({{ type: "contel_outlook_auth", token: data.token, user_name: data.user_name }}, window.location.origin);
            window.close();
          }}
        }} catch (e) {{}}
      }}
      if (window.Office && typeof Office.onReady === "function") {{
        Office.onReady(sendToParent);
      }} else {{
        sendToParent();
      }}
    }})();
  </script>
</body>
</html>"""
        return request.make_response(html, headers=[("Content-Type", "text/html; charset=utf-8")])

    # ------------------------------------------------------------------
    # JSON API (Bearer token auth)
    # ------------------------------------------------------------------
    @http.route("/contel_outlook/api/login", type="http", auth="none", methods=["POST", "OPTIONS"], csrf=False, cors="*")
    def api_login(self):
        if request.httprequest.method == "OPTIONS":
            return request.make_response("", status=204)
        data = self._parse_json_body()
        login = (data.get("login") or "").strip()
        password = data.get("password") or ""
        if not login or not password:
            return self._json_response({"error": _("Introduce tu usuario y contraseña de Odoo.")}, status=400)

        try:
            credential = {"login": login, "password": password, "type": "password"}
            auth_info = request.env["res.users"]._login(request.db, credential, {"interactive": False})
            uid = auth_info["uid"] if isinstance(auth_info, dict) else auth_info
        except AccessDenied:
            return self._json_response({"error": _("Usuario o contraseña incorrectos.")}, status=401)
        except Exception as exc:
            _logger.warning("Contel Outlook login error: %s", exc)
            return self._json_response({"error": _("No se pudo iniciar sesión en Odoo.")}, status=401)

        request.update_env(user=uid)
        user = request.env.user
        token = request.env["res.users.apikeys"]._generate(
            _API_SCOPE,
            f"Contel Outlook ({user.login})",
            datetime.datetime.now() + datetime.timedelta(days=365),
        )
        return self._json_response(
            {
                "token": token,
                "user_name": user.name,
                "user_login": user.login,
            }
        )

    @http.route("/contel_outlook/api/context", type="http", auth="none", methods=["POST", "OPTIONS"], csrf=False, cors="*")
    def api_context(self):
        if request.httprequest.method == "OPTIONS":
            return request.make_response("", status=204)
        user = self._authenticate_token()
        if not user:
            return self._json_response({"error": "unauthorized"}, status=401)

        data = self._parse_json_body()
        email = (data.get("email") or "").strip()
        name = (data.get("name") or "").strip()
        mode = (data.get("mode") or "company").strip().lower()
        search_term = (data.get("search_term") or "").strip()

        partner, company, normalized = self._resolve_sender_partner_and_company(email)
        Ticket = request.env["helpdesk.ticket"]

        company_tickets = Ticket
        if partner or company:
            dom = [("active", "=", True)]
            if partner and company:
                dom.extend(["|", ("partner_id", "=", partner.id), ("customer_id", "=", company.id)])
            elif company:
                dom.append(("customer_id", "=", company.id))
            else:
                dom.append(("partner_id", "=", partner.id))
            company_tickets = Ticket.search(dom, order="closed asc, create_date desc, id desc", limit=15)

        recent_tickets = Ticket.search(
            [("active", "=", True)],
            order="closed asc, create_date desc, id desc",
            limit=15,
        )

        search_tickets = Ticket
        if search_term:
            search_tickets = Ticket.search(
                [
                    ("active", "=", True),
                    "|",
                    "|",
                    ("name", "ilike", search_term),
                    ("number", "ilike", search_term),
                    ("customer_id.name", "ilike", search_term),
                ],
                order="closed asc, create_date desc, id desc",
                limit=20,
            )

        partner_info = {
            "id": partner.id if partner else False,
            "name": (partner.name if partner else name) or normalized or _("Contacto"),
            "email": (partner.email if partner else normalized) or email,
            "phone": (partner.phone or partner.mobile or "") if partner else "",
        }
        company_info = False
        if company:
            addr_parts = [p for p in [company.street, company.zip, company.city] if p]
            company_info = {
                "id": company.id,
                "name": company.name,
                "address": ", ".join(addr_parts),
                "phone": company.phone or company.mobile or "",
                "email": company.email or "",
            }

        return self._json_response(
            {
                "user_name": user.name,
                "partner": partner_info,
                "company": company_info,
                "mode": mode,
                "company_tickets": [self._format_ticket(t) for t in company_tickets],
                "recent_tickets": [self._format_ticket(t) for t in recent_tickets],
                "search_tickets": [self._format_ticket(t) for t in search_tickets],
            }
        )

    @http.route("/contel_outlook/api/ticket/create", type="http", auth="none", methods=["POST", "OPTIONS"], csrf=False, cors="*")
    def api_ticket_create(self):
        if request.httprequest.method == "OPTIONS":
            return request.make_response("", status=204)
        user = self._authenticate_token()
        if not user:
            return self._json_response({"error": "unauthorized"}, status=401)

        data = self._parse_json_body()
        email = (data.get("email") or "").strip()
        name = (data.get("name") or "").strip()
        subject = html2plaintext(data.get("subject") or "").strip() or _("Caso creado desde Outlook")
        body_html = (data.get("body_html") or "").strip()

        partner, company, normalized = self._resolve_sender_partner_and_company(email)
        channel = request.env.ref("helpdesk_mgmt.helpdesk_ticket_channel_email", raise_if_not_found=False)
        teams = user.helpdesk_team_ids.filtered(lambda t: t.active)
        team = teams.sorted(lambda t: (t.sequence, t.id))[:1] or request.env["helpdesk.ticket.team"].search(
            [("active", "=", True)], order="sequence, id", limit=1
        )

        sender_label = (partner.name if partner else name) or normalized or _("Contacto Outlook")
        sender_email = (partner.email if partner else normalized) or email

        vals = {
            "name": subject,
            "description": _("<p>Caso creado desde Outlook (ver correo en «Correos añadidos»).</p>"),
            "channel_id": channel.id if channel else False,
            "partner_name": sender_label,
            "partner_email": sender_email or False,
            "caller_name": sender_label,
        }
        if company:
            vals["customer_id"] = company.id
        if partner and not partner.is_company:
            vals["partner_id"] = partner.id
            if company and not partner.parent_id:
                try:
                    partner.check_access("write")
                    partner.write({"parent_id": company.id})
                except Exception:
                    pass
        if team:
            vals["team_id"] = team.id
            if team.company_id:
                vals["company_id"] = team.company_id.id

        ticket = request.env["helpdesk.ticket"].with_company(
            vals.get("company_id") or request.env.company.id
        ).create(vals)
        if hasattr(ticket, "_append_outlook_email"):
            ticket._append_outlook_email(
                subject=subject,
                body_html=body_html,
                sender_label=sender_label,
                sender_email=sender_email,
            )
        return self._json_response({"ticket": self._format_ticket(ticket)})

    @http.route("/contel_outlook/api/ticket/append", type="http", auth="none", methods=["POST", "OPTIONS"], csrf=False, cors="*")
    def api_ticket_append(self):
        if request.httprequest.method == "OPTIONS":
            return request.make_response("", status=204)
        user = self._authenticate_token()
        if not user:
            return self._json_response({"error": "unauthorized"}, status=401)

        data = self._parse_json_body()
        ticket_id = data.get("ticket_id")
        if not ticket_id:
            return self._json_response({"error": _("Falta el caso destino.")}, status=400)

        ticket = request.env["helpdesk.ticket"].browse(int(ticket_id)).exists()
        if not ticket:
            return self._json_response({"error": _("No se ha encontrado el caso.")}, status=404)

        email = (data.get("email") or "").strip()
        name = (data.get("name") or "").strip()
        subject = html2plaintext(data.get("subject") or "").strip()
        body_html = (data.get("body_html") or "").strip()
        partner, _company, normalized = self._resolve_sender_partner_and_company(email)
        sender_label = (partner.name if partner else name) or normalized or _("Remitente Outlook")
        sender_email = (partner.email if partner else normalized) or email

        if hasattr(ticket, "_append_outlook_email"):
            ticket._append_outlook_email(
                subject=subject or None,
                body_html=body_html,
                sender_label=sender_label,
                sender_email=sender_email,
            )
        ticket.message_post(
            body=Markup("<p><strong>Correo añadido desde Contelnet Outlook</strong> (De: %s · Asunto: %s)</p>")
            % (sender_email or sender_label, subject or "-")
        )
        return self._json_response({"ok": True, "ticket": self._format_ticket(ticket)})
