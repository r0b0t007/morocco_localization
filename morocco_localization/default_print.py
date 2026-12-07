"""« Facture Maroc » as the default print of sales invoices and credit notes (CHW-104).

A switch in Morocco Localization Settings, off by default. When on, the Sales Invoice default print
format is « Facture Maroc », set again after every migrate (so it wins over ERPNext's install, which
sets « Sales Invoice Classic »). When turned off, ERPNext's default comes back. To choose another
format in Customize Form, turn the switch off first: a migrate would set « Facture Maroc » again.
"""

import frappe
from frappe import _
from frappe.utils import cint

SETTINGS = "Morocco Localization Settings"
SWITCH = "facture_maroc_par_defaut"
DOCTYPE = "Sales Invoice"
FORMAT = "Facture Maroc"
ERPNEXT_DEFAULT = "Sales Invoice Classic"


def is_on() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS, SWITCH)))


def format_usable() -> bool:
	return frappe.db.get_value("Print Format", FORMAT, "disabled") == 0


def check_format(settings) -> None:
	"""Settings validate: the switch needs the format, enabled."""
	if cint(settings.get(SWITCH)) and not format_usable():
		frappe.throw(
			_(
				"Le format d'impression « {0} » est désactivé ou absent : réactivez-le avant de cocher « {1} »."
			).format(FORMAT, _(settings.meta.get_label(SWITCH)))
		)


def apply_default_print_format() -> None:
	"""after_migrate and settings save: the Sales Invoice default follows the switch."""
	current = frappe.get_meta(DOCTYPE).default_print_format
	if is_on():
		if not format_usable():
			# The format itself is synced before after_migrate: only a hand change disables it.
			frappe.log_error(
				title=_("Format « {0} » désactivé").format(FORMAT),
				message=_(
					"« {0} » est coché dans {1}, mais le format est désactivé : les factures s'impriment "
					"avec un autre format."
				).format(_(frappe.get_meta(SETTINGS).get_label(SWITCH)), _(SETTINGS)),
			)
			return
		if current != FORMAT:
			set_default(FORMAT)
	elif current == FORMAT:
		set_default(ERPNEXT_DEFAULT if frappe.db.exists("Print Format", ERPNEXT_DEFAULT) else None)


def set_default(print_format: str | None) -> None:
	"""One Property Setter holds the default; a new one replaces the others on the same property."""
	if print_format:
		frappe.make_property_setter(
			{
				"doctype": DOCTYPE,
				"doctype_or_field": "DocType",
				"property": "default_print_format",
				"value": print_format,
				"property_type": "Link",
			},
			validate_fields_for_doctype=False,
		)
	else:
		frappe.db.delete("Property Setter", {"doc_type": DOCTYPE, "property": "default_print_format"})
	frappe.clear_cache(doctype=DOCTYPE)
