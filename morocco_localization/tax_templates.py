"""Tax templates ERPNext creates for a Moroccan company (CHW-102).

ERPNext's data for Morocco (setup_wizard/data/country_wise_tax.json) misspells the country: a new
company gets « Morroco VAT 20% » and « Morroco VAT 10% » as sales, purchase and item tax templates.
They are renamed « Morocco VAT … », and the records that use them follow:
- when a company is saved and ERPNext has just made them (a new company, or a country changed to
  Morocco);
- after the company's « create default tax template » button, which does not save the company;
- at install on a site that has companies already, and once through a patch on sites installed
  before.

ERPNext skips a template only when the company has its title, so once renamed it would make them
again. The button refuses when the company has them, as it did before the rename. A change of
country back to Morocco still makes them again: each is merged into the renamed one when the two
are the same (links moved, duplicate deleted), and left for a person to sort out otherwise.

ERPNext also writes « VAT 20% @ 20.0 » on each tax row it makes (taxes_setup.py), in English, and
ERPNext's own print formats (quotes, orders, delivery notes, purchases) and the tax breakup show the
row's description as the tax line's label: it becomes « TVA 20 % » on the templates and on draft
documents, at the same moments, when the row's rate is still the one in the text. Submitted and
cancelled documents keep what they printed. « Facture Maroc » prints its own TVA label and rate.

Not done in a before_insert renaming the title: ERPNext inserts with ignore_if_duplicate, and Frappe
then inserts the template's tax rows under the existing one, which would charge the TVA twice.
"""

import frappe
from frappe import _
from frappe.model.rename_doc import rename_doc
from frappe.utils import flt

MISSPELLED = "Morroco "
CORRECT = "Morocco "
COUNTRY = "Morocco"

DOCTYPES = (
	"Sales Taxes and Charges Template",
	"Purchase Taxes and Charges Template",
	"Item Tax Template",
)

# Compared before a merge, besides the tax rows.
HEADER_FIELDS = ("disabled", "tax_category")
# Not compared on tax rows.
ROW_BOOKKEEPING = {"name", "parent", "parentfield", "parenttype", "idx", "docstatus"}

# ERPNext's description of its Moroccan tax rows, the label printed instead, and the rate the row
# must still have (a copy changed to 14 % keeps its text and is left for a person to relabel).
DESCRIPTIONS = {"VAT 20% @ 20.0": ("TVA 20 %", 20), "VAT 10% @ 10.0": ("TVA 10 %", 10)}
TAX_ROWS = ("Sales Taxes and Charges", "Purchase Taxes and Charges")


def company_saved(doc, method=None) -> None:
	"""Company, on update: ERPNext makes the templates in its own on_update, which runs first, when
	the company is new or its country changed (check_country_change, on validate, sets the flag)."""
	if doc.country == COUNTRY and frappe.flags.country_change:
		fix_template_names(doc.name)
		fix_tax_descriptions(doc.name)


def after_install() -> None:
	"""Companies made before the app was installed; the patches are marked done at install."""
	fix_template_names()
	fix_tax_descriptions()


class CompanyTaxTemplates:
	"""extend_doctype_class mixin for Company: the button makes the templates without saving it."""

	@frappe.whitelist()
	def create_default_tax_template(self):
		frappe.only_for(("System Manager", "Accounts Manager"))
		if self.country == COUNTRY and _has_templates(self.name):
			# ERPNext would make them all again, with its « VAT 20% » and « VAT 10% » accounts if
			# those were renamed. Raised, not printed: ERPNext's form then says nothing was created.
			frappe.throw(
				_(
					"La société {0} a déjà ses modèles de taxes « Morocco VAT ». Pour en ajouter un, "
					"créez-le depuis la liste des modèles."
				).format(frappe.bold(self.name)),
				title=_("Modèles de taxes existants"),
			)
		super().create_default_tax_template()
		if self.country == COUNTRY:
			fix_template_names(self.name)
			fix_tax_descriptions(self.name)


def _has_templates(company: str) -> bool:
	return any(
		frappe.db.exists(doctype, {"company": company, "title": ("like", f"{prefix}%")})
		for doctype in DOCTYPES
		for prefix in (CORRECT, MISSPELLED)
	)


def fix_template_names(company: str | None = None) -> None:
	"""Rename the misspelled templates of a company, or of all companies. One that fails is rolled
	back and logged, and the others go on: never stops a company save, an install or a migrate."""
	for doctype in DOCTYPES:
		filters = {"title": ("like", f"{MISSPELLED}%")}
		if company:
			filters["company"] = company
		for row in frappe.get_all(doctype, filters=filters, fields=["name", "title"]):
			# LIKE ignores case; a title typed « MORROCO … » by hand is left to its author.
			if not row.title.startswith(MISSPELLED):
				continue
			savepoint = "morocco_tax_template_name"
			frappe.db.savepoint(savepoint)
			try:
				_fix(doctype, row.name, row.title)
			except Exception:
				frappe.db.rollback(save_point=savepoint)
				frappe.log_error(
					title=_("Modèle de taxes {0} non renommé").format(row.name),
					message=_(
						"Renommez-le « Morocco … » et vérifiez qu'un seul modèle de vente et un seul "
						"d'achat sont « Par défaut ».\n\n{0}"
					).format(frappe.get_traceback()),
				)


def _fix(doctype: str, old: str, old_title: str) -> None:
	title = CORRECT + old_title.removeprefix(MISSPELLED)
	new = old.replace(old_title, title, 1)
	if new == old:
		return
	merge = bool(frappe.db.exists(doctype, new))
	if merge and not _can_merge(doctype, old, new):
		return
	rename_doc(
		doctype, old, new, merge=merge, ignore_permissions=True, show_alert=False, rebuild_search=False
	)
	if not merge:
		frappe.db.set_value(doctype, new, "title", title, update_modified=False)


def fix_tax_descriptions(company: str | None = None) -> None:
	"""ERPNext's English description on the tax rows of a Moroccan company, or of all of them,
	becomes its French label: templates and draft documents only (docstatus 0)."""
	companies = [company] if company else frappe.get_all("Company", {"country": COUNTRY}, pluck="name")
	if not companies:
		return
	account = frappe.qb.DocType("Account")
	of_companies = frappe.qb.from_(account).select(account.name).where(account.company.isin(companies))
	for child in TAX_ROWS:
		row = frappe.qb.DocType(child)
		for english, (french, rate) in DESCRIPTIONS.items():
			(
				frappe.qb.update(row)
				.set(row.description, french)
				.where(row.description == english)
				.where(row.rate == rate)
				.where(row.docstatus == 0)
				.where(row.account_head.isin(of_companies))
			).run()


def _can_merge(doctype: str, duplicate: str, target: str) -> bool:
	"""ERPNext's template made again is merged into the renamed one when both are the same: tax rows,
	disabled, tax category. The target becomes the default if the duplicate was and no other
	template of the company is, so the company keeps one."""
	old, new = frappe.get_doc(doctype, duplicate), frappe.get_doc(doctype, target)
	if _content(old) != _content(new):
		frappe.log_error(
			title=_("Modèle de taxes {0} non fusionné avec {1}").format(duplicate, target),
			message=_(
				"Les deux modèles diffèrent : choisissez celui à garder et fusionnez l'autre "
				"(Renommer, « Fusionner avec l'existant »)."
			),
		)
		return False
	if (
		old.get("is_default")
		and not new.get("is_default")
		and not frappe.db.exists(
			doctype, {"company": new.company, "is_default": 1, "name": ("not in", (duplicate, target))}
		)
	):
		frappe.db.set_value(doctype, target, "is_default", 1, update_modified=False)
	return True


def _content(doc) -> tuple:
	header = tuple(doc.get(field) for field in HEADER_FIELDS)
	rows = sorted(repr(sorted(_row(row).items())) for row in doc.taxes)
	return header, rows


def _row(row) -> dict:
	values = {}
	for df in row.meta.fields:
		if df.fieldname in ROW_BOOKKEEPING or df.fieldtype in frappe.model.no_value_fields:
			continue
		value = row.get(df.fieldname)
		if df.fieldtype in ("Float", "Currency", "Percent"):
			value = flt(value, row.precision(df.fieldname))
		values[df.fieldname] = value or None
	return values
