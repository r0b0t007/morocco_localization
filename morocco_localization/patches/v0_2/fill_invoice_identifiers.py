"""Invoices saved before CHW-103 take their customer's ICE, IF and RC, once (CHW-104).

The fields are fixtures, synced after the patches: they are synced here first."""

from frappe.utils.fixtures import sync_fixtures

from morocco_localization.legal_identifiers import fill_invoice_identifiers


def execute():
	sync_fixtures("morocco_localization")
	fill_invoice_identifiers()
