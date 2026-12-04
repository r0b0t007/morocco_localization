"""Cheques received, on their own account until they are cashed (CHW-110).

In Morocco a customer cheque is not cash: it is deposited at the bank and cashed days later, and the
accountant follows it on "chèques et valeurs à encaisser" (5111 in the CGNC). ERPNext's "Cheque" mode
of payment has no account, so a cheque payment falls back to the cash account.

When turned on in Morocco Localization Settings, each company gets one account for these cheques,
set as its default account on a mode of payment for cheques RECEIVED ("Chèque client" unless the
settings name another). ERPNext's own "Cheque" mode is left alone: it also serves the cheques the
company writes, which leave from the bank, so it cannot point at cheques to cash.

The account is, in this order: the company's account with the number in the settings (51111
"Chèques en portefeuille" in the CGNC chart), else its account with the name in the settings, else
a new one. A new account goes in the group whose number starts the settings' number (511 for
51111), else in the group of the bank accounts, else next to the cash account.

It waits until the company has a bank account of its own (a default bank account, or another Bank
account): ERPNext takes a company's only Bank account as its bank for every payment, so a cheques
account alone would receive supplier and staff payments. Saving the company runs it again.

It is done once per company and then left
to the accountant: renaming, moving or removing the account, or changing the mode of payment, is
never undone here. A company created later gets its account when ERPNext has made its chart.
"""

import frappe
from frappe import _
from frappe.utils import cint

SETTINGS = "Morocco Localization Settings"
RECEIVED_CHEQUE_MODE = "Chèque client"
DONE_KEY = "morocco_localization_cheque_account::{company}"
# A stored name, not a label: never translated, so the account is found again whoever saves.
DEFAULT_ACCOUNT_NAME = "Chèques à encaisser"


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
			# enabled is explicit: a document built from a dict does not get the field defaults.
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": RECEIVED_CHEQUE_MODE,
				"type": "Bank",
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
	return RECEIVED_CHEQUE_MODE


def setup_all_companies() -> None:
	"""After migrate and when the settings are saved: every company not done yet. Unlike a Company
	save, a failure here is raised: it stops the migrate (or the settings save) so it is seen."""
	if not is_enabled():
		return
	for company in frappe.get_all("Company", pluck="name"):
		setup_company(company)


def company_saved(doc, method=None) -> None:
	"""Company on_update: a new company gets its account once ERPNext has made its chart.
	A failure is logged and never stops the company from being saved (the setup wizard saves it)."""
	if not is_enabled():
		return
	savepoint = "morocco_cheque_account"
	frappe.db.savepoint(savepoint)
	try:
		setup_company(doc.name)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(title=_("Compte des chèques à encaisser non créé pour {0}").format(doc.name))


def setup_company(company: str) -> str | None:
	"""Create the company's cheque account and set it on the cheque mode of payment, once.
	Returns the account, or None when there is nothing to do yet (no chart, or no bank account)."""
	key = DONE_KEY.format(company=company)
	if frappe.db.get_default(key):
		return None
	parent = cheque_account_parent(company)
	if not parent or not has_own_bank_account(company):
		return None
	mode = cheque_mode_of_payment()

	conf = settings()
	name = (conf.get("cheque_account_name") or "").strip() or DEFAULT_ACCOUNT_NAME
	number = (conf.get("cheque_account_number") or "").strip() or None
	account = None
	if number:
		account = frappe.db.get_value(
			"Account", {"company": company, "account_number": number, "is_group": 0}
		)
	if not account:
		account = frappe.db.get_value("Account", {"company": company, "account_name": name, "is_group": 0})
	if not account:
		parent = numbered_parent(company, number) or parent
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
	current = next((row.default_account for row in mode_doc.accounts if row.company == company), None)
	if current is None:
		mode_doc.append("accounts", {"company": company, "default_account": account})
		mode_doc.save(ignore_permissions=True)
	elif current != account:
		# Someone already chose an account for this company: left as it is, but said.
		frappe.log_error(
			title=_("Mode de paiement {0} : compte déjà choisi pour {1}").format(mode, company),
			message=_(
				"Le mode de paiement pointe vers {0}, pas vers le compte des chèques à encaisser {1}. "
				"Rien n'a été changé ; corrigez le mode de paiement si nécessaire."
			).format(current, account),
		)

	frappe.db.set_default(key, account)
	return account


def has_own_bank_account(company: str) -> bool:
	"""A default bank account, or a Bank account other than the cheques one."""
	if frappe.db.get_value("Company", company, "default_bank_account"):
		return True
	conf = settings()
	name = (conf.get("cheque_account_name") or "").strip() or DEFAULT_ACCOUNT_NAME
	number = (conf.get("cheque_account_number") or "").strip()
	banks = frappe.get_all(
		"Account",
		filters={"company": company, "account_type": "Bank", "is_group": 0, "disabled": 0},
		fields=["account_name", "account_number"],
	)
	return any(b.account_name != name and not (number and b.account_number == number) for b in banks)


def numbered_parent(company: str, number: str | None) -> str | None:
	"""The group whose number is the longest start of `number` (511 for 51111), if any."""
	if not number:
		return None
	groups = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 1, "account_number": ["is", "set"], "disabled": 0},
		fields=["name", "account_number"],
	)
	matches = [g for g in groups if number.startswith(g.account_number) and g.account_number != number]
	return max(matches, key=lambda g: len(g.account_number)).name if matches else None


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
