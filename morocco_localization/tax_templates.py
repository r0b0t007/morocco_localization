"""Tax templates ERPNext creates for a Moroccan company (CHW-102).

ERPNext's data for Morocco (setup_wizard/data/country_wise_tax.json) misspells the country: a new
company gets « Morroco VAT 20% » and « Morroco VAT 10% » as sales, purchase and item tax templates.
They are renamed « Morocco VAT … », and the records that use them follow:
- when a company is saved, after ERPNext has made them in its own on_update (a new company, or a
  country changed to Morocco);
- after the company's « create default tax template » button, which does not save the company;
- at install on a site that has companies already, and once through a patch on sites installed
  before.

ERPNext skips a template whose title the company already has, so once renamed, the button or a
change of country makes the misspelled ones again. Those duplicates are merged into the renamed
templates: their links move over and they are deleted, so the company keeps one default template.
"""

import frappe
from frappe import _
from frappe.model.rename_doc import rename_doc
from frappe.utils import flt

MISSPELLED = "Morroco "
CORRECT = "Morocco "
COUNTRY = "Morocco"
# The templates in ERPNext's data, renamed.
TITLES = ("Morocco VAT 20%", "Morocco VAT 10%")

DOCTYPES = (
	"Sales Taxes and Charges Template",
	"Purchase Taxes and Charges Template",
	"Item Tax Template",
)


def company_saved(doc, method=None) -> None:
	"""Company, on update. A failure is logged and never stops the company from being saved (the
	setup wizard saves it)."""
	if doc.country != COUNTRY:
		return
	savepoint = "morocco_tax_template_names"
	frappe.db.savepoint(savepoint)
	try:
		fix_template_names(doc.name)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		# After a change of country, ERPNext's new templates may leave two defaults: keep one.
		frappe.log_error(
			title=_("Modèles de taxes « Morroco » non renommés pour {0}").format(doc.name),
			message=_(
				"Renommez-les « Morocco … » et vérifiez qu'un seul modèle de vente et un seul d'achat "
				"sont « Par défaut ».\n\n{0}"
			).format(frappe.get_traceback()),
		)


def after_install() -> None:
	"""Companies made before the app was installed; the patch is marked done at install."""
	fix_template_names()


class CompanyTaxTemplates:
	"""extend_doctype_class mixin for Company: the button makes the templates without saving it."""

	@frappe.whitelist()
	def create_default_tax_template(self):
		# ERPNext looks for its own titles: with the templates renamed, it would make them again, and
		# its « VAT 20% » and « VAT 10% » accounts too if they were renamed or removed. As before the
		# rename, the button does nothing when they exist.
		if has_all_templates(self.name):
			frappe.msgprint(_("Les modèles de taxes par défaut existent déjà."))
			return
		super().create_default_tax_template()
		fix_template_names(self.name)


def has_all_templates(company: str) -> bool:
	"""Whether the company has every template ERPNext's data makes, renamed. Should ERPNext's data
	change, the button runs as in ERPNext and its new templates are renamed after it."""
	return all(
		set(TITLES) <= set(frappe.get_all(doctype, {"company": company}, pluck="title"))
		for doctype in DOCTYPES
	)


def fix_template_names(company: str | None = None) -> None:
	"""Rename the misspelled templates of a company, or of all companies. One whose correct name
	exists is merged into it when both have the same tax rows (ERPNext's template made again);
	otherwise both are left for a person to sort out, and the case is logged."""
	for doctype in DOCTYPES:
		filters = {"title": ("like", f"{MISSPELLED}%")}
		if company:
			filters["company"] = company
		for row in frappe.get_all(doctype, filters=filters, fields=["name", "title"]):
			# LIKE ignores case; a title typed « MORROCO … » by hand is left to its author.
			if not row.title.startswith(MISSPELLED):
				continue
			title = CORRECT + row.title.removeprefix(MISSPELLED)
			name = row.name.replace(row.title, title, 1)
			if name == row.name:
				continue
			merge = bool(frappe.db.exists(doctype, name))
			if merge and not _merge_into(doctype, row.name, name):
				continue
			rename_doc(
				doctype,
				row.name,
				name,
				merge=merge,
				ignore_permissions=True,
				show_alert=False,
				rebuild_search=False,
			)
			if not merge:
				frappe.db.set_value(doctype, name, "title", title, update_modified=False)


def _merge_into(doctype: str, duplicate: str, target: str) -> bool:
	"""Whether the duplicate can be merged into the target: same tax rows. The target then becomes
	the default template if the duplicate was, so the company keeps one."""
	old, new = frappe.get_doc(doctype, duplicate), frappe.get_doc(doctype, target)
	if _rows(old) != _rows(new):
		frappe.log_error(
			title=_("Modèle de taxes {0} non fusionné avec {1}").format(duplicate, target),
			message=_(
				"Les deux modèles n'ont pas les mêmes lignes de taxes : choisissez celui à garder et "
				"fusionnez l'autre (Renommer, « Fusionner avec l'existant »)."
			),
		)
		return False
	if old.get("is_default") and not new.get("is_default"):
		frappe.db.set_value(doctype, target, "is_default", 1, update_modified=False)
	return True


def _rows(doc) -> list[tuple]:
	if doc.doctype == "Item Tax Template":
		return sorted((row.tax_type, flt(row.tax_rate)) for row in doc.taxes)
	return sorted((row.account_head, row.charge_type, flt(row.rate)) for row in doc.taxes)
