"""Cheques received, on their own account until they are cashed (CHW-110).

In Morocco a customer cheque is not cash: it is deposited at the bank and cashed days later, and the
accountant follows it on "chèques et valeurs à encaisser" (5111 in the CGNC). ERPNext's "Cheque" mode
of payment has no account, so a cheque payment falls back to the cash account.

When turned on in Morocco Localization Settings, each company gets one account for these cheques,
set as its default account on a mode of payment for cheques RECEIVED ("Chèque client" unless the
settings name another). ERPNext's own "Cheque" mode is left alone: it also serves the cheques the
company writes, which leave from the bank, so it cannot point at cheques to cash. It is done once per company and then left
to the accountant: renaming, moving or removing the account, or changing the mode of payment, is
never undone here. A company created later gets its account when ERPNext has made its chart.
"""

import frappe
from frappe import _
from frappe.utils import cint

SETTINGS = "Morocco Localization Settings"
RECEIVED_CHEQUE_MODE = "Chèque client"
DONE_KEY = "morocco_localization_cheque_account::{company}"


def settings():
	return frappe.get_cached_doc(SETTINGS)


def is_enabled() -> bool:
	return bool(cint(settings().get("cheque_account_enabled")))


def cheque_mode_of_payment() -> str:
	"""The mode of payment for cheques received: the one in the settings, else "Chèque client",
	created when missing."""
	chosen = settings().get("cheque_mode_of_payment")
	if chosen:
		return chosen
	if not frappe.db.exists("Mode of Payment", RECEIVED_CHEQUE_MODE):
		frappe.get_doc(
			{"doctype": "Mode of Payment", "mode_of_payment": RECEIVED_CHEQUE_MODE, "type": "Bank"}
		).insert(ignore_permissions=True)
	return RECEIVED_CHEQUE_MODE


def setup_all_companies() -> None:
	"""After migrate and when the settings are saved: every company not done yet."""
	if not is_enabled():
		return
	for company in frappe.get_all("Company", pluck="name"):
		setup_company(company)


def company_saved(doc, method=None) -> None:
	"""Company on_update: a new company gets its account once ERPNext has made its chart.
	A failure is logged and never stops the company from being saved (the setup wizard saves it)."""
	if not is_enabled():
		return
	try:
		setup_company(doc.name)
	except Exception:
		frappe.log_error(title=_("Compte des chèques à encaisser non créé pour {0}").format(doc.name))


def setup_company(company: str) -> str | None:
	"""Create the company's cheque account and set it on the cheque mode of payment, once.
	Returns the account, or None when there is nothing to do yet (no chart)."""
	key = DONE_KEY.format(company=company)
	if frappe.db.get_default(key):
		return None
	parent = cheque_account_parent(company)
	if not parent:
		return None
	mode = cheque_mode_of_payment()

	conf = settings()
	name = (conf.get("cheque_account_name") or "").strip() or _("Chèques à encaisser")
	account = frappe.db.get_value("Account", {"company": company, "account_name": name, "is_group": 0})
	if not account:
		number = (conf.get("cheque_account_number") or "").strip() or None
		if number and frappe.db.exists("Account", {"company": company, "account_number": number}):
			number = None
		cash = frappe.db.get_value("Company", company, "default_cash_account")
		account_doc = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"account_number": number,
				"parent_account": parent,
				"company": company,
				"account_type": "Bank",
				"account_currency": frappe.db.get_value("Company", company, "default_currency"),
			}
		)
		category = cash and frappe.db.get_value("Account", cash, "account_category")
		if category and account_doc.meta.has_field("account_category"):
			account_doc.account_category = category
		account = account_doc.insert(ignore_permissions=True).name

	mode_doc = frappe.get_doc("Mode of Payment", mode)
	if not any(row.company == company for row in mode_doc.accounts):
		mode_doc.append("accounts", {"company": company, "default_account": account})
		mode_doc.save(ignore_permissions=True)

	frappe.db.set_default(key, account)
	return account


def cheque_account_parent(company: str) -> str | None:
	"""The group of the company's bank accounts, else the group of its cash account. None before the
	company has a chart."""
	bank_group = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 1, "account_type": "Bank", "disabled": 0},
		"name",
		order_by="lft desc",
	)
	if bank_group:
		return bank_group
	cash = frappe.db.get_value("Company", company, "default_cash_account")
	return cash and frappe.db.get_value("Account", cash, "parent_account")
