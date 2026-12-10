"""Moroccan legal identifiers: ICE, IF, RC, TP, CNSS (CHW-103, printed by CHW-104).

Custom Fields (fixtures of this app): on Company, the seller's identifiers and its legal form and
capital, printed at the foot of every invoice page (art. 145 CGI); on Customer and Supplier, ICE
and IF (and RC for customers); on Sales Invoice, the customer's ICE, IF and RC copied when the
invoice is saved, so that a later change of the customer does not change an issued invoice (a
credit note takes those of the invoice it corrects). The
seller's identifiers are read from the Company when printing: a change there (a new capital)
shows on reprints of older invoices.

The ICE (Identifiant Commun de l'Entreprise) has 15 digits. Spaces typed in it are removed; any
other form is refused. A customer or supplier given an ICE that another already has gets a warning,
not a refusal (CHW-109). The other identifiers vary in length and are kept as typed.

A customer of type Individual, a consumer, has none: its form hides them, its ICE is not refused (spaces
are still removed) nor compared with others, and it gives none to its invoices. Companies and
partnerships (SNC, SCS) have them, and so does a customer with no type, ERPNext's default being
Company. A sole trader with an ICE is a Company here. What an Individual's record holds is kept, and
shows again if its type changes (CHW-103).
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, escape_html, flt

ICE_DIGITS = 15
# The customer type without legal identifiers; the form hides them for it (Custom Fields).
INDIVIDUAL_TYPE = "Individual"


def has_identifiers(customer_type: str | None) -> bool:
	return customer_type != INDIVIDUAL_TYPE


def clean_ice(value: str | None) -> str:
	return re.sub(r"[\s.\-]", "", value or "")


def validate_ice(doc, method=None) -> None:
	"""Company, Customer, Supplier: a filled ICE has exactly 15 digits. An Individual customer's is
	only cleaned: its form hides the ICE, which could not be corrected there."""
	if not doc.meta.has_field("ice") or not doc.get("ice"):
		return
	ice = clean_ice(doc.ice)
	if doc.doctype == "Customer" and not has_identifiers(doc.get("customer_type")):
		doc.ice = ice
		return
	if not re.fullmatch(rf"[0-9]{{{ICE_DIGITS}}}", ice):
		frappe.throw(
			_("L'ICE doit compter exactement {0} chiffres ({1} saisi).").format(
				ICE_DIGITS, escape_html(doc.ice)
			),
			title=_("ICE invalide"),
		)
	doc.ice = ice
	warn_shared_ice(doc)


def warn_shared_ice(doc) -> None:
	"""Customer, Supplier: say which others have the same ICE, when it is entered or changed. A
	warning only: the ICE identifies a company, and a company's shops or trade names may each be a
	record; two records may also be a duplicate to merge. Not during imports, patches or installs:
	Data Import would show the warning as the error of a later failed row. Customers are compared
	with customers that have identifiers, also when one gets them back, its type changed from
	Individual. Customers have a type (mandatory): one written without it is not compared."""
	if doc.doctype not in ("Customer", "Supplier"):
		return
	before = doc.get_doc_before_save()
	regained = (
		doc.doctype == "Customer" and before is not None and not has_identifiers(before.get("customer_type"))
	)
	if not (doc.has_value_changed("ice") or regained):
		return
	if frappe.flags.in_import or frappe.flags.in_patch or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	filters = {"ice": doc.ice, "name": ("!=", doc.name)}
	if doc.doctype == "Customer":
		filters["customer_type"] = ("!=", INDIVIDUAL_TYPE)
	total = frappe.db.count(doc.doctype, filters)
	if not total:
		return
	# Links to the records the user may read, at most five; the others are counted.
	shown = frappe.get_list(doc.doctype, filters=filters, pluck="name", limit=5)
	names = ", ".join(frappe.utils.get_link_to_form(doc.doctype, name) for name in shown)
	if total > len(shown):
		names = ", ".join(
			part for part in (names, _("{0} autre(s) fiche(s)").format(total - len(shown))) if part
		)
	frappe.msgprint(
		_(
			"L'ICE {0} est déjà celui de : {1}. Une même entreprise peut avoir plusieurs "
			"établissements ; sinon, il s'agit peut-être d'un doublon à fusionner."
		).format(escape_html(doc.ice), names),
		title=_("ICE déjà utilisé"),
		indicator="orange",
	)


# Customer field -> Sales Invoice field.
CUSTOMER_IDENTIFIERS = {
	"ice": "ice_client",
	"identifiant_fiscal": "identifiant_fiscal_client",
	"registre_commerce": "registre_commerce_client",
}


def copy_customer_identifiers(doc, method=None) -> None:
	"""Sales Invoice: copy the customer's identifiers on each save and on submit (not after). A
	credit note copies those printed on the invoice it corrects. An Individual customer gives none,
	whatever its record holds."""
	fields = {source: target for source, target in CUSTOMER_IDENTIFIERS.items() if doc.meta.has_field(target)}
	if not fields:
		return
	if doc.get("return_against"):
		values = frappe.db.get_value("Sales Invoice", doc.return_against, list(fields.values()), as_dict=True)
		values = {source: (values or {}).get(target) for source, target in fields.items()}
	elif doc.customer:
		values = frappe.db.get_value("Customer", doc.customer, [*fields, "customer_type"], as_dict=True)
		if values and not has_identifiers(values.customer_type):
			values = None
	else:
		values = None
	for source, target in fields.items():
		doc.set(target, (values or {}).get(source))


def fill_invoice_identifiers() -> None:
	"""Patch, once: invoices saved before the copy existed take their customer's current
	identifiers. Only empty fields are filled; cancelled invoices are left as they are, and so are
	Individual customers' invoices (the rule of copy_customer_identifiers)."""
	meta = frappe.get_meta("Sales Invoice")
	for source, target in CUSTOMER_IDENTIFIERS.items():
		if not meta.has_field(target) or not frappe.get_meta("Customer").has_field(source):
			continue
		invoice = frappe.qb.DocType("Sales Invoice")
		customer = frappe.qb.DocType("Customer")
		(
			frappe.qb.update(invoice)
			.join(customer)
			.on(customer.name == invoice.customer)
			.set(invoice[target], customer[source])
			.where(invoice.docstatus != 2)
			.where(customer.customer_type.isnull() | (customer.customer_type != INDIVIDUAL_TYPE))
			.where((invoice[target].isnull()) | (invoice[target] == ""))
			.where(customer[source].isnotnull() & (customer[source] != ""))
			.run()
		)


# Identifiers art. 145 CGI requires on the seller's invoices, in the order they print.
SELLER_REQUIRED = (
	("registre_commerce", "RC"),
	("identifiant_fiscal", "IF"),
	("taxe_professionnelle", "TP"),
	("ice", "ICE"),
)


def warn_missing(doc, method=None) -> None:
	"""Sales Invoice, on submit: say which legal identifiers the printed invoice will lack.

	A warning, not a refusal: whether a missing identifier blocks the invoice is the tenant's
	accountant's call. A customer with identifiers (any type but Individual) is warned about when
	the invoice has no ICE; an Individual whose record holds identifiers, when they are left off.
	Not on a credit note: it prints the identifiers of the invoice it corrects."""
	if not frappe.get_meta("Company").has_field("ice"):
		return
	company = frappe.get_cached_doc("Company", doc.company)
	missing = [label for field, label in SELLER_REQUIRED if not (company.get(field) or "").strip()]
	messages = []
	if missing:
		messages.append(
			_("La société {0} n'a pas de {1} : la facture imprimée ne les porte pas.").format(
				escape_html(doc.company), ", ".join(missing)
			)
		)
	# A copied ICE means a customer with identifiers: nothing to say, and nothing to read.
	if not doc.get("return_against") and not doc.get("ice_client"):
		customer = (
			frappe.db.get_value(
				"Customer", doc.customer, ["customer_type", *CUSTOMER_IDENTIFIERS], as_dict=True
			)
			or {}
		)
		name = escape_html(doc.customer_name or doc.customer)
		if has_identifiers(customer.get("customer_type")):
			messages.append(
				_("Le client {0} est une entreprise sans ICE : renseignez-le sur sa fiche.").format(name)
			)
		elif any(customer.get(field) for field in CUSTOMER_IDENTIFIERS):
			# Its record holds identifiers its type keeps off the invoice: a sole trader typed Individual?
			messages.append(
				_(
					"Le client {0} est de type Individuel : ses ICE, IF et RC ne sont pas imprimés. Si "
					"c'est une entreprise, changez son type en Société."
				).format(name)
			)
	from morocco_localization.invoice_print import default_payment_mode, is_tva, mentions, tva_accounts

	accounts = tva_accounts(doc.company)
	if not any(is_tva(tax, accounts) for tax in doc.get("taxes") or []):
		messages.append(
			_("Aucune ligne de TVA : la facture imprimée ne porte pas de TVA, ni de mention d'exonération.")
		)
	elif accounts is None:
		messages.append(
			_(
				"Comptes de TVA non renseignés : indiquez-les dans Morocco Localization Settings, "
				"« Comptes de TVA facturée »."
			)
		)
	if accounts is not None:
		# A tax on the net total, on a tax account that is not a TVA one: likely a TVA rate whose
		# account is missing from the list. It prints after the total TTC, its lines "Exonéré".
		for tax in doc.get("taxes") or []:
			if (
				tax.charge_type == "On Net Total"
				and tax.account_head not in accounts
				and flt(tax.tax_amount_after_discount_amount)
				and frappe.get_cached_value("Account", tax.account_head, "account_type") == "Tax"
			):
				messages.append(
					_(
						"Ligne de taxes {0} : le compte {1} n'est pas un compte de TVA facturée, la "
						"facture l'imprime hors TVA. S'il s'agit de TVA, ajoutez-le dans Morocco "
						"Localization Settings, « Comptes de TVA facturée »."
					).format(tax.idx, escape_html(tax.account_head))
				)

	has_mode = any(row.mode_of_payment for row in doc.get("payment_schedule") or []) or any(
		row.mode_of_payment for row in doc.get("payments") or []
	)
	if not has_mode and not default_payment_mode() and not cint(doc.get("is_return")):
		messages.append(
			_(
				"Aucun mode de règlement : indiquez-le dans l'échéancier, ou un mode par défaut dans "
				"Morocco Localization Settings."
			)
		)
	if not mentions():
		messages.append(
			_(
				"Aucune mention de pénalités de retard (loi 69-21) : ajoutez-la dans Morocco "
				"Localization Settings, « Mentions en bas de facture »."
			)
		)
	if messages:
		frappe.msgprint(
			"<br>".join(messages), title=_("Mentions légales manquantes"), indicator="orange", alert=False
		)
