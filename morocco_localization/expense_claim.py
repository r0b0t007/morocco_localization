"""Checks on Frappe HRMS Expense Claim for Moroccan books (CHW-379).

These run only on sites that have HRMS: the hook is keyed on the Expense Claim DocType, and this app
never requires HRMS. They run after the HRMS controller has set each line's account.
"""

import frappe
from erpnext.accounts.utils import FiscalYearError, get_fiscal_year
from frappe import _
from frappe.utils import getdate

# HRMS creates this account and maps every expense type to it when a company is saved
# (hrms.overrides.company). It has no number and merges charges that the CPC keeps apart. The name
# is translated in the language of whoever saved the company, so every enabled language is checked.
HRMS_DEFAULT_ACCOUNT_NAME = "Expense Claims"
LANGUAGES_TO_CHECK = ("fr", "ar")


def validate(doc, method=None) -> None:
	refuse_taxes(doc)
	refuse_hrms_default_account(doc)
	warn_expenses_in_earlier_fiscal_year(doc)


def refuse_taxes(doc) -> None:
	"""A receipt amount includes TVA, and HRMS adds a tax row on top of it: the employee is overpaid.

	Recoverable TVA needs an invoice in the company's name; it goes through a Purchase Invoice.
	"""
	if doc.get("taxes"):
		frappe.throw(
			_(
				"Une note de frais ne prend pas de ligne de taxe : le montant d'un reçu est déjà TTC, "
				"et la taxe s'ajouterait au remboursement. Pour récupérer la TVA d'une facture au nom "
				"de la société, saisissez une facture d'achat au fournisseur."
			),
			title=_("Taxes non autorisées"),
		)


def hrms_default_account_names() -> set[str]:
	names = {HRMS_DEFAULT_ACCOUNT_NAME, _(HRMS_DEFAULT_ACCOUNT_NAME)}
	names.update(_(HRMS_DEFAULT_ACCOUNT_NAME, lang=lang) for lang in LANGUAGES_TO_CHECK)
	return names


def refuse_hrms_default_account(doc) -> None:
	default_names = hrms_default_account_names()
	for row in doc.get("expenses") or []:
		if not row.default_account:
			continue
		account_name = frappe.db.get_value("Account", row.default_account, "account_name")
		if account_name in default_names:
			frappe.throw(
				_(
					"Ligne {0} : le type de dépense {1} est rattaché au compte {2}, que HRMS crée par "
					"défaut. Indiquez le compte de charge de ce type pour la société {3} dans le type "
					"de note de frais."
				).format(
					row.idx,
					frappe.bold(row.expense_type),
					frappe.bold(row.default_account),
					frappe.bold(doc.company),
				),
				title=_("Compte de charge à choisir"),
			)


def _fiscal_year(date, company: str) -> str | None:
	try:
		return get_fiscal_year(date, company=company)[0]
	except FiscalYearError:
		return None


def warn_expenses_in_earlier_fiscal_year(doc) -> None:
	"""The GL is dated on the claim's posting date, so an expense from an earlier year lands in the
	wrong year. Warn; whether to accrue it is the accountant's call."""
	if not doc.posting_date:
		return
	claim_year = _fiscal_year(doc.posting_date, doc.company)
	rows = [
		str(row.idx)
		for row in doc.get("expenses") or []
		if row.expense_date
		and getdate(row.expense_date) < getdate(doc.posting_date)
		and _fiscal_year(row.expense_date, doc.company) != claim_year
	]
	if rows:
		frappe.msgprint(
			_(
				"Lignes {0} : la dépense date d'un exercice antérieur à celui de la note de frais. "
				"Elle sera comptée dans l'exercice de la note ; voyez avec le comptable."
			).format(", ".join(rows)),
			title=_("Dépense d'un exercice antérieur"),
			indicator="orange",
		)
